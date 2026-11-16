"""Pasaporte local: observaciones ADB, evaluaciones manuales y trazabilidad."""
import html
import json
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

TESTS = ('Pantalla', 'Táctil', 'Cámara', 'Micrófono', 'Altavoz', 'Botones', 'Carga', 'Wi-Fi')
RESULTS = ('Sin probar', 'Correcto', 'Falla')
WORKFLOWS = ('Recibido', 'En revisión', 'En reparación', 'Listo', 'Entregado')


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def number(value, low=None, high=None):
    try:
        value = float(value)
        if not math.isfinite(value) or (low is not None and value < low) or (high is not None and value > high):
            return None
        return value
    except (ValueError, TypeError):
        return None


def parse_snapshot(serial, props_text, battery_text='', disk_text='', errors=None):
    props = dict(re.findall(r'^\[([^\]]+)\]: \[(.*)\]$', props_text, re.M))
    battery = dict(re.findall(r'^\s*([^:\n]+):\s*([^\n]+)', battery_text, re.M))
    raw_level, scale = number(battery.get('level'), 0), number(battery.get('scale'), 1)
    level = (100 * raw_level / scale) if raw_level is not None and scale else None
    if level is not None and not 0 <= level <= 100:
        level = None
    temp = number(battery.get('temperature'), -500, 2000)
    disk = None
    for line in disk_text.splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[-1] == '/data':
            total, used, free = (number(x, 0) for x in parts[1:4])
            if total and used is not None and free is not None and used <= total:
                disk = dict(total_kib=total, used_kib=used, free_kib=free, used_percent=100*used/total)
    return dict(serial=serial, created=now(), model=props.get('ro.product.model') or 'Modelo no disponible',
                manufacturer=props.get('ro.product.manufacturer') or '—', android=props.get('ro.build.version.release') or '—',
                sdk=props.get('ro.build.version.sdk') or '—', build=props.get('ro.build.display.id') or '—',
                security_patch=props.get('ro.build.version.security_patch') or '—',
                boot_state=props.get('ro.boot.verifiedbootstate') or 'No informado',
                battery_level=level, temperature_c=temp/10 if temp is not None else None,
                battery_status={'2':'Cargando','3':'Descargando','4':'Sin cargar','5':'Completa'}.get(battery.get('status'),'No informado'),
                # Android's battery health enum is a status, never capacity health in percent.
                battery_health={'1':'Desconocida','2':'Buena (estado Android)','3':'Sobrecalentamiento','4':'Batería agotada','5':'Sobretensión','6':'Fallo no especificado','7':'Fría'}.get(battery.get('health'),'No informado'),
                storage=disk, errors=errors or {})


def validate_details(data):
    result = {k:str(data.get(k,''))[:limit] for k,limit in [('label',100),('location',150),('notes',2000)]}
    result['workflow'] = data.get('workflow','Recibido')
    if result['workflow'] not in WORKFLOWS:
        raise ValueError('Estado de servicio no válido.')
    result['currency'] = str(data.get('currency','MXN')).upper()
    if result['currency'] not in ('MXN','USD','EUR'):
        raise ValueError('Elige MXN, USD o EUR.')
    for key in ('value','cost'):
        raw=data.get(key)
        result[key] = None if raw in ('',None) else number(raw,0,1e12)
        if raw not in ('',None) and result[key] is None:
            raise ValueError('Valor y costo deben ser importes positivos, sin símbolos monetarios.')
    tests=data.get('tests',{})
    if not isinstance(tests,dict):raise ValueError('Resultados inválidos.')
    result['tests'] = {key:tests.get(key,'Sin probar') for key in TESTS}
    if any(v not in RESULTS for v in result['tests'].values()):raise ValueError('Resultado de prueba inválido.')
    return result


class PassportStore:
    def __init__(self, path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS devices(serial TEXT PRIMARY KEY, metadata TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY, serial TEXT NOT NULL, created TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, serial TEXT NOT NULL, created TEXT NOT NULL, kind TEXT NOT NULL, summary TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS valuations(id INTEGER PRIMARY KEY, serial TEXT NOT NULL, created TEXT NOT NULL, currency TEXT NOT NULL, value REAL, cost REAL);
            CREATE INDEX IF NOT EXISTS snapshot_device ON snapshots(serial,id);
            CREATE INDEX IF NOT EXISTS event_device ON events(serial,id);
            CREATE INDEX IF NOT EXISTS valuation_device ON valuations(serial,id);
            ''')

    @contextmanager
    def connect(self):
        connection=sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def serials(self):
        with self.connect() as db:return [r[0] for r in db.execute('SELECT serial FROM devices ORDER BY rowid DESC')]

    def snapshot(self, data):
        serial=data.get('serial')
        if not isinstance(serial,str) or not serial:raise ValueError('La lectura no tiene número de serie.')
        created=data.get('created') or now()
        encoded=json.dumps(data,ensure_ascii=False,allow_nan=False)
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO devices(serial) VALUES (?)',(serial,))
            db.execute('INSERT INTO snapshots(serial,created,payload) VALUES (?,?,?)',(serial,created,encoded))
            db.execute('INSERT INTO events(serial,created,kind,summary,payload) VALUES (?,?,?,?,?)',
                       (serial,created,'Lectura ADB','Información del teléfono guardada',encoded))

    def details(self,serial,data):
        details=validate_details(data);created=now()
        encoded=json.dumps(details,ensure_ascii=False,allow_nan=False)
        with self.connect() as db:
            old=db.execute('SELECT metadata FROM devices WHERE serial=?',(serial,)).fetchone()
            if not old:raise ValueError('Primero lee el teléfono para crear su ficha.')
            previous=json.loads(old[0])
            db.execute('UPDATE devices SET metadata=? WHERE serial=?',(encoded,serial))
            if any(details.get(k)!=previous.get(k) for k in ('currency','value','cost')) and (details['value'] is not None or details['cost'] is not None):
                db.execute('INSERT INTO valuations(serial,created,currency,value,cost) VALUES (?,?,?,?,?)',
                           (serial,created,details['currency'],details['value'],details['cost']))
            db.execute('INSERT INTO events(serial,created,kind,summary,payload) VALUES (?,?,?,?,?)',
                       (serial,created,'Evaluación manual',details['workflow']+' · '+str(sum(v!='Sin probar' for v in details['tests'].values()))+'/'+str(len(TESTS))+' pruebas revisadas',encoded))
        return details

    def record(self,serial):
        with self.connect() as db:
            row=db.execute('SELECT metadata FROM devices WHERE serial=?',(serial,)).fetchone()
            snapshots=[json.loads(r[0]) for r in db.execute('SELECT payload FROM snapshots WHERE serial=? ORDER BY id',(serial,))]
            events=[dict(created=r[0],kind=r[1],summary=r[2],payload=json.loads(r[3])) for r in db.execute('SELECT created,kind,summary,payload FROM events WHERE serial=? ORDER BY id DESC',(serial,))]
            valuations=[dict(created=r[0],currency=r[1],value=r[2],cost=r[3]) for r in db.execute('SELECT created,currency,value,cost FROM valuations WHERE serial=? ORDER BY id',(serial,))]
        return dict(schema_version=1,serial=serial,metadata=json.loads(row[0]) if row else {},snapshots=snapshots,events=events,valuations=valuations)


def margin(details):
    value,cost=details.get('value'),details.get('cost')
    return 100*(value-cost)/value if value and cost is not None else None


def html_report(record):
    escape=lambda value:html.escape(str(value if value is not None else 'No registrado'))
    latest=record['snapshots'][-1] if record['snapshots'] else {}
    meta=record['metadata']
    identity=''.join('<tr><th>'+escape(k)+'</th><td>'+escape(v)+'</td></tr>' for k,v in [
        ('Serie',record['serial']),('Modelo',latest.get('model')),('Fabricante',latest.get('manufacturer')),('Android',latest.get('android')),
        ('Última lectura',latest.get('created')),('Carga de batería (%)',latest.get('battery_level')),('Estado de batería Android',latest.get('battery_health')),
        ('Ubicación',meta.get('location')),('Estado de servicio',meta.get('workflow')),('Valor estimado manual',meta.get('value')),('Costo manual',meta.get('cost')),('Moneda',meta.get('currency'))])
    tests=''.join('<tr><td>'+escape(k)+'</td><td>'+escape(meta.get('tests',{}).get(k,'Sin probar'))+'</td></tr>' for k in TESTS)
    events=''.join('<tr><td>'+escape(e['created'])+'</td><td>'+escape(e['kind'])+'</td><td>'+escape(e['summary'])+'</td></tr>' for e in record['events'])
    return '<!doctype html><html lang="es"><meta charset="utf-8"><title>Pasaporte del dispositivo</title><style>body{font:16px system-ui;background:#100a1a;color:#efe7ff;max-width:1000px;margin:40px auto;padding:24px}h1,h2{color:#bf86ff}table{width:100%;border-collapse:collapse;margin:20px 0}td,th{padding:12px;border-bottom:1px solid #49315d;text-align:left}p{line-height:1.6}.note{color:#b8a5cc} @media print{body{background:white;color:black}}</style><h1>Pasaporte del dispositivo</h1><p class="note">Generado '+escape(now())+' · ADB Toolkit PRO</p><table>'+identity+'</table><h2>Evaluación manual</h2><p>Estos resultados fueron registrados por el operador. No acreditan pruebas automáticas.</p><table>'+tests+'</table><h2>Notas</h2><p style="white-space:pre-wrap">'+escape(meta.get('notes',''))+'</p><h2>Historial</h2><table>'+events+'</table><p class="note">La carga de batería no es una estimación de capacidad o desgaste. No se verifican bloqueo de operador, borrado seguro ni certificaciones regulatorias.</p></html>'


class DevicePassport:
    def passport_tab(self):
        f=self.sections['pasaporte']
        self.section(f,'◈ Pasaporte del dispositivo','Identidad, diagnóstico e historial del equipo en un solo lugar.')
        self.passport_store=None;self.passport_serial=None;self.passport_record=None;self.passport_reading=False
        self.passport_choice=tk.StringVar();self.passport_chart_mode=tk.StringVar(value='Carga de batería')
        row=self.row(f)
        self.passport_combo=ttk.Combobox(row,textvariable=self.passport_choice,state='readonly',width=30)
        self.passport_combo.pack(side='left',fill='x',expand=True,padx=(0,8))
        self.passport_combo.bind('<<ComboboxSelected>>',self.passport_choose)
        for label,command,style in [('⟳ Leer teléfono',self.passport_capture,'Accent.TButton'),('✎ Evaluar / editar',self.passport_edit,'TButton'),('⬇ Exportar ficha',self.passport_export,'TButton')]:
            button=ttk.Button(row,text=label,command=command,style=style);button.pack(side='left',padx=3)
        self.passport_notice=tk.Label(f,text='',bg=self.C['BG'],fg=self.C['FG_DIM'],anchor='w',font=('Segoe UI',9))
        self.passport_notice.pack(fill='x',pady=(6,4))
        shell=ttk.Frame(f);shell.pack(fill='both',expand=True)
        self.passport_canvas=tk.Canvas(shell,bg=self.C['BG'],highlightthickness=0)
        scroll=ttk.Scrollbar(shell,command=self.passport_canvas.yview);scroll.pack(side='right',fill='y')
        self.passport_canvas.configure(yscrollcommand=scroll.set);self.passport_canvas.pack(side='left',fill='both',expand=True)
        self.passport_body=tk.Frame(self.passport_canvas,bg=self.C['BG'])
        window=self.passport_canvas.create_window(0,0,window=self.passport_body,anchor='nw')
        self.passport_canvas.bind('<Configure>',lambda e:self.passport_canvas.itemconfigure(window,width=e.width))
        self.passport_body.bind('<Configure>',lambda e:self.passport_canvas.configure(scrollregion=self.passport_canvas.bbox('all')))
        # Only scroll this page when the pointer is over it; don't hijack other consoles.
        def wheel(event):
            if self.active_section!='pasaporte':return
            if event.num in (4,5):delta=-1 if event.num==4 else 1
            else:delta=-1 if event.delta>0 else 1
            self.passport_canvas.yview_scroll(delta*3,'units')
        self.bind('<MouseWheel>',wheel,add='+');self.bind('<Button-4>',wheel,add='+');self.bind('<Button-5>',wheel,add='+')
        try:
            self.passport_store=PassportStore(Path.home()/'.adb_toolkit_passports.sqlite3')
        except (OSError,sqlite3.Error) as exc:self.passport_notice.config(text='No se pudo abrir el historial local: '+str(exc))
        self.passport_options()
        if self.passport_store and getattr(self,'passport_serials',[]):self.passport_load(self.target() or self.passport_serials[0])
        else:self.passport_render()

    def passport_options(self):
        if not self.passport_store:return
        try:
            self.passport_serials=self.passport_store.serials()
            current=self.target()
            if current and current not in self.passport_serials:self.passport_serials.insert(0,current)
            self.passport_combo['values']=[self._display_for(s) for s in self.passport_serials]
            if self.passport_serial in self.passport_serials:self.passport_combo.current(self.passport_serials.index(self.passport_serial))
        except sqlite3.Error as exc:self.passport_notice.config(text='Error al leer historial: '+str(exc))

    def passport_choose(self,event=None):
        index=self.passport_combo.current()
        if index>=0:self.passport_load(self.passport_serials[index])

    def passport_load(self,serial):
        if not self.passport_store:return
        try:
            self.passport_serial=serial;self.passport_record=self.passport_store.record(serial)
            self.passport_options();self.passport_render()
        except (sqlite3.Error,ValueError) as exc:self.toast('No se pudo leer la ficha: '+str(exc),'error')

    def passport_device_changed(self):
        if not hasattr(self,'passport_combo'):return
        self.passport_options()
        if self.target():self.passport_load(self.target())
        else:self.passport_render()

    def passport_capture(self):
        if self.passport_reading or not self.require_device():return
        if not self.passport_store:return self.toast('El historial local no está disponible.','error')
        serial=self.target()
        if getattr(self,'_device_states',{}).get(serial) not in (None,'device'):
            return self.toast('Inicia Android y autoriza la depuración USB para leer la ficha.','warning')
        self.passport_reading=True;self.passport_notice.config(text='Leyendo información de '+serial+'…')
        def work():
            errors={}
            props=self.run(['shell','getprop'],serial,30)
            outputs=[]
            for name,command in [('bateria',['shell','dumpsys','battery']),('almacenamiento',['shell','df','-k','/data'])]:
                try:outputs.append(self.run(command,serial,30))
                except Exception as exc:outputs.append('');errors[name]=str(exc)
            data=parse_snapshot(serial,props,*outputs,errors=errors)
            self.passport_store.snapshot(data)
            return data
        def done(data):
            self.passport_reading=False
            if 'failure' in data:
                self.passport_notice.config(text='No se pudo leer el teléfono: '+data['failure'])
                self.toast('Lectura incompleta; no se guardó una nueva ficha.','error')
                return
            self.passport_options()
            # Keep another phone's selected ficha intact when connection changes mid-read.
            if self.target()==serial:
                self.passport_load(serial)
                self.passport_notice.config(text='Lectura guardada: '+data['created']+(' · Algunas lecturas no estuvieron disponibles.' if data['errors'] else ''))
            else:self.passport_notice.config(text='Lectura de '+serial+' guardada en el historial; cambió la selección ADB.')
        def safe_work():
            try:return work()
            except Exception as exc:
                return {'failure':str(exc)}
        self.background(safe_work,done)

    def passport_card(self,parent,title):
        frame=tk.Frame(parent,bg=self.C['PANEL'],highlightthickness=1,highlightbackground=self.C['PANEL_ALT'])
        tk.Label(frame,text=title,bg=self.C['PANEL'],fg=self.C['FG'],font=('Segoe UI',11,'bold'),anchor='w').pack(fill='x',padx=18,pady=(14,10))
        return frame

    def passport_render(self):
        if not hasattr(self,'passport_body'):return
        for child in self.passport_body.winfo_children():child.destroy()
        self.passport_body.configure(bg=self.C['BG'])
        record=self.passport_record or dict(serial=None,metadata={},snapshots=[],events=[],valuations=[])
        snapshots=record['snapshots'];latest=snapshots[-1] if snapshots else {};meta=record['metadata'];serial=record['serial']
        hero=tk.Frame(self.passport_body,bg=self.C['PANEL'],highlightthickness=1,highlightbackground=self.C['PANEL_ALT']);hero.pack(fill='x',pady=(0,12))
        phone=tk.Canvas(hero,width=85,height=133,bg=self.C['PANEL'],highlightthickness=0);phone.pack(side='left',padx=(18,16),pady=14)
        phone.create_rectangle(10,3,74,126,fill=self.C['BG_ALT'],outline=self.C['ACCENT'],width=2)
        for index in range(8):phone.create_rectangle(15,14+index*12,69,26+index*12,fill=self.C['PANEL_ALT'] if index%2 else self.C['BG'],outline='')
        phone.create_line(34,9,50,9,fill=self.C['ACCENT2'],width=2);phone.create_text(42,65,text='ADB',fill=self.C['ACCENT'],font=('Consolas',13,'bold'))
        identity=tk.Frame(hero,bg=self.C['PANEL']);identity.pack(side='left',fill='both',expand=True,pady=16)
        tk.Label(identity,text=meta.get('label') or latest.get('model') or 'Crea el pasaporte de tu teléfono',bg=self.C['PANEL'],fg=self.C['FG'],font=('Segoe UI',18,'bold'),anchor='w',wraplength=580,justify='left').pack(anchor='w')
        subtitle=(latest.get('manufacturer','')+'  /  Android '+latest.get('android','—')) if snapshots else 'Conecta un equipo y pulsa «Leer teléfono».'
        tk.Label(identity,text=subtitle,bg=self.C['PANEL'],fg=self.C['ACCENT'],font=('Consolas',10)).pack(anchor='w',pady=(4,8))
        for text in ['Serie: '+(serial or 'Sin seleccionar'),'Ubicación: '+(meta.get('location') or 'Sin registrar'),'Última lectura: '+latest.get('created','Sin lecturas guardadas')]:
            tk.Label(identity,text=text,bg=self.C['PANEL'],fg=self.C['FG_DIM'],font=('Segoe UI',9),anchor='w').pack(anchor='w',pady=1)
        badge=tk.Frame(hero,bg=self.C['PANEL']);badge.pack(side='right',padx=20,pady=20)
        connected=serial and serial==self.target() and getattr(self,'_device_states',{}).get(serial)=='device'
        tk.Label(badge,text='●  ADB conectado' if connected else '○  Archivo local' if serial else '○  Sin dispositivo',bg=self.C['PANEL'],fg=self.C['GREEN'] if connected else self.C['FG_DIM'],font=('Consolas',9)).pack(anchor='e')
        tk.Label(badge,text=meta.get('workflow') or 'Sin evaluar',bg=self.C['PANEL_ALT'],fg=self.C['ACCENT'],padx=12,pady=6,font=('Segoe UI',10,'bold')).pack(anchor='e',pady=12)
        metrics=tk.Frame(self.passport_body,bg=self.C['BG']);metrics.pack(fill='x',pady=(0,12))
        amount=meta.get('value');cost=meta.get('cost');currency=meta.get('currency','MXN');profit=margin(meta)
        values=[('VALOR ESTIMADO',f'{amount:,.2f} {currency}' if amount is not None else 'Sin registrar','Evaluación manual'),('MARGEN ESTIMADO',f'{profit:.1f} %' if profit is not None else 'Sin registrar','(Valor − costo) / valor'),('CARGA DE BATERÍA',f"{latest['battery_level']:.0f} %" if latest.get('battery_level') is not None else 'No disponible','Lectura ADB, no salud de capacidad'),('EVALUACIÓN MANUAL',f"{sum(v!='Sin probar' for v in meta.get('tests',{}).values())}/{len(TESTS)}",'Pruebas revisadas por el operador')]
        for i,(title,value,hint) in enumerate(values):
            metrics.columnconfigure(i,weight=1,uniform='passportmetrics')
            card=tk.Frame(metrics,bg=self.C['PANEL'],highlightthickness=1,highlightbackground=self.C['PANEL_ALT']);card.grid(row=0,column=i,sticky='nsew',padx=(0 if i==0 else 4,0))
            tk.Frame(card,bg=self.C['ACCENT'] if i%2==0 else self.C['ACCENT2'],height=2).pack(fill='x')
            for text,color,font in [(title,'FG_DIM',('Consolas',9)),(value,'FG',('Segoe UI',16,'bold')),(hint,'FG_DIM',('Segoe UI',8))]:
                tk.Label(card,text=text,bg=self.C['PANEL'],fg=self.C[color],font=font,wraplength=220,justify='left',anchor='w').pack(fill='x',padx=14,pady=7)
        upper=tk.Frame(self.passport_body,bg=self.C['BG']);upper.pack(fill='x',pady=(0,12));upper.columnconfigure(0,weight=3);upper.columnconfigure(1,weight=1)
        chart=self.passport_card(upper,'Evolución registrada');chart.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        mode=ttk.Combobox(chart,textvariable=self.passport_chart_mode,state='readonly',values=('Carga de batería','Valor y costo'),width=22);mode.pack(anchor='w',padx=18,pady=(0,4))
        self.passport_chart=tk.Canvas(chart,bg=self.C['PANEL'],height=210,highlightthickness=0);self.passport_chart.pack(fill='x',padx=12,pady=(0,12))
        self.passport_chart.bind('<Configure>',lambda e:self.passport_draw_chart());mode.bind('<<ComboboxSelected>>',lambda e:self.passport_draw_chart())
        insight=self.passport_card(upper,'◈ Lectura de la ficha');insight.grid(row=0,column=1,sticky='nsew')
        tk.Frame(insight,bg=self.C['ACCENT2'],height=2).pack(fill='x',padx=18)
        lines=[]
        if not snapshots:lines.append('Aún no hay lecturas ADB. Lee el teléfono para comenzar.')
        if latest.get('battery_level') is not None and latest['battery_level']<20:lines.append('Carga baja: conecta el cargador antes de operaciones largas.')
        if latest.get('temperature_c') is not None:lines.append(f"Temperatura informada: {latest['temperature_c']:.1f} °C.")
        storage=latest.get('storage')
        if storage:lines.append(f"Almacenamiento usado: {storage['used_percent']:.1f} %.")
        pending=len(TESTS)-sum(v!='Sin probar' for v in meta.get('tests',{}).values())
        lines.append(f'{pending} pruebas manuales pendientes.');lines.append('El historial se guarda en esta laptop, incluso al desconectar el equipo.')
        if latest.get('errors'):lines.append('Lecturas incompletas: '+', '.join(latest['errors'])+'.')
        for text in lines:tk.Label(insight,text='• '+text,bg=self.C['PANEL'],fg=self.C['FG_DIM'],wraplength=240,justify='left',anchor='w',font=('Segoe UI',9)).pack(fill='x',padx=18,pady=8)
        lower=tk.Frame(self.passport_body,bg=self.C['BG']);lower.pack(fill='x',pady=(0,12));lower.columnconfigure(0,weight=1);lower.columnconfigure(1,weight=1)
        facts=self.passport_card(lower,'Diagnóstico ADB · última lectura');facts.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        facts_data=[('Versión Android / SDK',latest.get('android','—')+' / '+latest.get('sdk','—')),('Parche de seguridad',latest.get('security_patch','—')),('Estado de batería',latest.get('battery_health','No informado')),('Carga / alimentación',latest.get('battery_status','No informado')),('Verified Boot',latest.get('boot_state','No informado'))]
        if storage:facts_data.append(('Espacio libre',f"{storage['free_kib']/1024**2:.1f} GiB"))
        for key,value in facts_data:self.passport_pair(facts,key,value)
        review=self.passport_card(lower,'Resultados · evaluación manual');review.grid(row=0,column=1,sticky='nsew')
        for key in TESTS:
            result=meta.get('tests',{}).get(key,'Sin probar');self.passport_pair(review,key,('✓ ' if result=='Correcto' else '✕ ' if result=='Falla' else '○ ')+result,'GREEN' if result=='Correcto' else 'RED' if result=='Falla' else 'FG_DIM')
        history=self.passport_card(self.passport_body,'Historial del dispositivo');history.pack(fill='x',pady=(0,12))
        if not record['events']:
            tk.Label(history,text='Las lecturas y evaluaciones que guardes aparecerán aquí.',bg=self.C['PANEL'],fg=self.C['FG_DIM']).pack(anchor='w',padx=18,pady=12)
        for event in record['events'][:40]:
            line=tk.Frame(history,bg=self.C['PANEL']);line.pack(fill='x',padx=18,pady=8)
            tk.Label(line,text='◉',bg=self.C['PANEL'],fg=self.C['ACCENT'],font=('Consolas',12)).pack(side='left',padx=(0,12))
            labels=tk.Frame(line,bg=self.C['PANEL']);labels.pack(side='left',fill='x',expand=True)
            tk.Label(labels,text=event['kind']+' · '+event['summary'],bg=self.C['PANEL'],fg=self.C['FG'],font=('Segoe UI',9,'bold'),anchor='w',wraplength=780,justify='left').pack(anchor='w')
            tk.Label(labels,text=event['created'],bg=self.C['PANEL'],fg=self.C['FG_DIM'],font=('Consolas',8)).pack(anchor='w',pady=(3,0))
        if len(record['events'])>40:tk.Label(history,text='Se muestran los 40 eventos más recientes. La exportación incluye el historial completo.',bg=self.C['PANEL'],fg=self.C['FG_DIM']).pack(padx=18,pady=10)
        if meta.get('notes'):
            notes=self.passport_card(self.passport_body,'Notas del servicio');notes.pack(fill='x',pady=(0,12))
            tk.Label(notes,text=meta['notes'],bg=self.C['PANEL'],fg=self.C['FG_DIM'],justify='left',wraplength=900).pack(anchor='w',padx=18,pady=12)
        self.passport_draw_chart()

    def passport_pair(self,parent,key,value,color='FG'):
        row=tk.Frame(parent,bg=self.C['PANEL']);row.pack(fill='x',padx=18,pady=7)
        tk.Label(row,text=key,bg=self.C['PANEL'],fg=self.C['FG_DIM'],font=('Segoe UI',9),anchor='w').pack(side='left')
        tk.Label(row,text=value,bg=self.C['PANEL'],fg=self.C[color],font=('Segoe UI',9),anchor='e',wraplength=225).pack(side='right')

    def passport_draw_chart(self):
        canvas=getattr(self,'passport_chart',None)
        if canvas is None or not canvas.winfo_exists():return
        canvas.delete('all');width=max(200,canvas.winfo_width());height=210
        record=self.passport_record or dict(snapshots=[],valuations=[],metadata={})
        series=[];currency=record['metadata'].get('currency','MXN')
        if self.passport_chart_mode.get()=='Carga de batería':
            observations=[(s['created'],s.get('battery_level')) for s in record['snapshots'] if s.get('battery_level') is not None][-30:]
            series=[('Carga (%)',observations,self.C['ACCENT'])];ymax=100
        else:
            valuations=[v for v in record['valuations'] if v['currency']==currency][-30:]
            series=[('Valor ('+currency+')',[(v['created'],v['value']) for v in valuations],self.C['ACCENT2']),('Costo ('+currency+')',[(v['created'],v['cost']) for v in valuations],self.C['YELLOW'])]
            ymax=max([v for _,points,_ in series for _,v in points if v is not None]+[1])*1.12
        dates=[d for d,v in series[0][1]] if series else []
        if not dates:
            canvas.create_text(width/2,95,text='Aún no hay observaciones para esta gráfica.\n'+('Lee el teléfono para registrar la carga.' if self.passport_chart_mode.get()=='Carga de batería' else 'Guarda una valoración manual para comenzar.'),fill=self.C['FG_DIM'],font=('Segoe UI',10),justify='center');return
        left,right,top,bottom=60,width-20,18,160
        for tick in range(5):
            y=bottom-(bottom-top)*tick/4;canvas.create_line(left,y,right,y,fill=self.C['PANEL_ALT'])
            canvas.create_text(left-8,y,text=f'{ymax*tick/4:,.0f}',anchor='e',fill=self.C['FG_DIM'],font=('Consolas',8))
        for label,points,color in series:
            coords=[]
            for index,(date,value) in enumerate(points):
                if value is None:
                    if len(coords)>=4:canvas.create_line(*coords,fill=color,width=2)
                    coords=[];continue
                x=left+(right-left)*(index/(len(dates)-1) if len(dates)>1 else .5);y=bottom-(bottom-top)*value/ymax
                coords.extend((x,y));canvas.create_oval(x-3,y-3,x+3,y+3,fill=color,outline='')
            if len(coords)>=4:canvas.create_line(*coords,fill=color,width=2)
        for x,date,anchor in [(left,dates[0],'w'),(right,dates[-1],'e')]:canvas.create_text(x,175,text=date[:16].replace('T',' '),anchor=anchor,fill=self.C['FG_DIM'],font=('Consolas',8))
        legend='    '.join('● '+label for label,_,_ in series)
        canvas.create_text(left,199,text=legend+'   · últimas 30 observaciones',anchor='w',fill=self.C['FG_DIM'],font=('Segoe UI',8))

    def passport_edit(self):
        if not self.passport_record or not self.passport_record['snapshots']:return self.toast('Primero lee el teléfono para crear su pasaporte.','warning')
        serial=self.passport_serial;meta=self.passport_record['metadata']
        dialog=tk.Toplevel(self);dialog.title('Evaluación del dispositivo');dialog.configure(bg=self.C['BG']);dialog.geometry('720x740');dialog.transient(self);dialog.grab_set()
        ttk.Label(dialog,text='Evaluación manual · '+serial,font=('Segoe UI',12,'bold')).pack(anchor='w',padx=18,pady=14)
        form=ttk.Frame(dialog,padding=18);form.pack(fill='x');variables={}
        fields=[('label','Nombre de la ficha'),('location','Ubicación'),('workflow','Estado del servicio'),('currency','Moneda'),('value','Valor estimado'),('cost','Costo registrado')]
        for i,(key,label) in enumerate(fields):
            var=tk.StringVar(value=meta.get(key) if meta.get(key) is not None else 'Recibido' if key=='workflow' else 'MXN' if key=='currency' else '');variables[key]=var
            ttk.Label(form,text=label).grid(row=i,column=0,sticky='w',pady=5)
            if key in ('workflow','currency'):widget=ttk.Combobox(form,textvariable=var,state='readonly',values=WORKFLOWS if key=='workflow' else ('MXN','USD','EUR'))
            else:widget=ttk.Entry(form,textvariable=var)
            widget.grid(row=i,column=1,sticky='ew',padx=10,pady=5)
        form.columnconfigure(1,weight=1)
        ttk.Label(dialog,text='Marca solo pruebas que hayas realizado. Sin probar es el estado inicial.').pack(anchor='w',padx=18,pady=6)
        checks=ttk.Frame(dialog,padding=(18,0));checks.pack(fill='x');tests={}
        for index,key in enumerate(TESTS):
            col=(index%2)*2;row=index//2;var=tk.StringVar(value=meta.get('tests',{}).get(key,'Sin probar'));tests[key]=var
            ttk.Label(checks,text=key).grid(row=row,column=col,sticky='w',pady=5)
            ttk.Combobox(checks,textvariable=var,state='readonly',values=RESULTS,width=14).grid(row=row,column=col+1,padx=(10,20),pady=5)
        ttk.Label(dialog,text='Notas').pack(anchor='w',padx=18,pady=(12,4))
        notes=tk.Text(dialog,height=4,bg=self.C['TEXT_BG'],fg=self.C['TEXT_FG'],insertbackground=self.C['FG'],font=('Segoe UI',10));notes.pack(fill='both',expand=True,padx=18);notes.insert('1.0',meta.get('notes',''))
        def save():
            try:
                data={key:var.get() for key,var in variables.items()};data['notes']=notes.get('1.0','end-1c');data['tests']={key:var.get() for key,var in tests.items()}
                self.passport_store.details(serial,data)
                if serial==self.passport_serial:self.passport_load(serial)
                dialog.destroy();self.toast('Evaluación guardada en el historial.','success')
            except (ValueError,sqlite3.Error) as exc:messagebox.showerror('Evaluación',str(exc),parent=dialog)
        ttk.Button(dialog,text='💾 Guardar evaluación',style='Accent.TButton',command=save).pack(pady=14)

    def passport_export(self):
        if not self.passport_record or not self.passport_record['snapshots']:return self.toast('Primero lee el teléfono para crear su pasaporte.','warning')
        name=re.sub(r'[^A-Za-z0-9_.-]','_',self.passport_serial)
        path=filedialog.asksaveasfilename(initialfile='pasaporte_'+name+'.html',defaultextension='.html',filetypes=[('Ficha imprimible HTML','*.html'),('Historial completo JSON','*.json')])
        if not path:return
        try:
            record=self.passport_store.record(self.passport_serial)
            content=json.dumps(record,ensure_ascii=False,indent=2,allow_nan=False) if Path(path).suffix.lower()=='.json' else html_report(record)
            Path(path).write_text(content,encoding='utf-8');self.toast('Pasaporte exportado.','success')
        except (OSError,ValueError,sqlite3.Error) as exc:messagebox.showerror('Exportar pasaporte',str(exc))
