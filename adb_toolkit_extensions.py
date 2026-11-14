"""Automatización, Magisk, galería y recuperación accesible para ADB Toolkit."""
import io
import json
import math
import os
import posixpath
import re
import secrets
import shlex
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
import tkinter as tk
from dataclasses import asdict
from adb_automation_core import SCHEMA, KEY_PRESETS, Step, execute_step, interruptible_sleep
try:
    from PIL import Image, ImageTk, ImageOps
except ImportError:
    Image = ImageTk = ImageOps = None


def validate_step(value):
    if not isinstance(value, dict):
        raise ValueError('Cada paso debe ser un objeto.')
    step = Step.from_dict(value)
    if not math.isfinite(step.delay) or not 0 <= step.delay <= 3600:
        raise ValueError('Espera entre pasos fuera de rango (0–3600).')
    fields = SCHEMA[step.type][1]
    for key, _, kind, default, *extra in fields:
        value = step.args.get(key, default)
        if kind in ('int', 'float'):
            value = int(value) if kind == 'int' else float(value)
            if not math.isfinite(value) or not 0 <= value <= 100000:
                raise ValueError('Valor numérico fuera de rango: ' + key)
        elif kind in ('str', 'key', 'choice'):
            value = str(value)
            if not value.strip():
                raise ValueError('Completa el campo: ' + key)
            if kind == 'choice' and value not in extra[0]:
                raise ValueError('Opción desconocida: ' + key)
        step.args[key] = value
    return step


class AutomationBackend:
    def __init__(self, app, stop):
        self.app, self.stop = app, stop

    def shell(self, serial, command, timeout=30):
        return self.app.extension_bytes(['shell', command], serial, self.stop, timeout).decode('utf-8','replace').strip()

    def screenshot(self, serial):
        return self.app.extension_bytes(['exec-out', 'screencap', '-p'], serial, self.stop)

    def find(self, serial, query, exact=False):
        remote = '/data/local/tmp/adbtoolkit_ui_' + secrets.token_hex(8) + '.xml'
        try:
            self.shell(serial, 'uiautomator dump ' + shlex.quote(remote), 40)
            root = ET.fromstring(self.app.extension_bytes(['exec-out', 'cat', remote], serial, self.stop))
            for node in root.iter('node'):
                for attr in ('text', 'content-desc', 'resource-id'):
                    value = node.get(attr, '').casefold()
                    if value and (value == query.casefold() if exact else query.casefold() in value):
                        bounds = re.findall(r'\d+', node.get('bounds', ''))
                        if len(bounds) == 4:
                            x1, y1, x2, y2 = map(int, bounds)
                            return (x1 + x2)//2, (y1 + y2)//2
        finally:
            if not self.app._closing:
                self.shell(serial, 'rm -f ' + shlex.quote(remote))
        return None


class ToolkitExtensions:
    def init_extensions(self):
        self.auto_steps = []
        self.auto_stop = threading.Event()
        self.auto_running = False
        self.auto_queue = __import__('queue').Queue()
        self.gallery_rows = []
        self.gallery_generation = 0
        self.screen_generation = 0
        self.auto_screen_busy = False
        self.auto_screen_serial = None
        self.auto_screen_map = None
        self.auto_live_job = None

    def extension_bytes(self, args, serial, stop=None, timeout=60):
        if not self.adb or not serial:
            raise RuntimeError('Selecciona un teléfono conectado con ADB.')
        process = subprocess.Popen([self.adb, '-s', serial] + args, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        with self._process_lock:
            self._active_processes.add(process)
        try:
            start = time.monotonic()
            while True:
                if self._closing or (stop and stop.is_set()):
                    process.kill(); process.communicate()
                    raise RuntimeError('Operación detenida.')
                try:
                    out, err = process.communicate(timeout=.2)
                    if process.returncode:
                        raise RuntimeError(err.decode(errors='replace') or 'ADB no pudo completar la operación.')
                    return out
                except subprocess.TimeoutExpired:
                    if time.monotonic() - start > timeout:
                        process.kill(); process.communicate()
                        raise RuntimeError('Tiempo de espera agotado.')
        finally:
            with self._process_lock:
                self._active_processes.discard(process)

    def _ext_log(self, widget, text):
        widget.insert('end', str(text) + '\n'); widget.see('end')

    def automation_tab(self):
        f = self.sections['automatizacion']
        self.section(f, '◈ Automatización', 'Crea secuencias con clics en la pantalla o importa los JSON de ADB Automator.')
        tools = self.row(f)
        for label, command in [('＋ Paso', self.auto_edit), ('✎ Editar', lambda: self.auto_edit(True)), ('⧉ Duplicar', self.auto_duplicate), ('↑', lambda: self.auto_move(-1)), ('↓', lambda: self.auto_move(1)), ('Eliminar', self.auto_delete), ('Abrir JSON', self.auto_load), ('Guardar JSON', self.auto_save)]:
            ttk.Button(tools, text=label, command=command).pack(side='left', padx=2)
        split = ttk.Panedwindow(f, orient='horizontal'); split.pack(fill='both', expand=True, pady=8)
        screen = ttk.Frame(split); editor = ttk.Frame(split); split.add(screen, weight=1); split.add(editor, weight=3)
        self.auto_canvas = tk.Canvas(screen, bg=self.C['TEXT_BG'], width=240, height=330, highlightthickness=1, highlightbackground=self.C['PANEL_ALT'])
        self.auto_canvas.pack(fill='both', expand=True)
        self.auto_canvas.create_text(120, 100, text='Conecta el teléfono y pulsa\n«Actualizar pantalla».', fill=self.C['FG_DIM'], justify='center')
        self.auto_canvas.bind('<ButtonPress-1>', self.auto_press)
        self.auto_canvas.bind('<ButtonRelease-1>', self.auto_release)
        ttk.Button(screen, text='⟳ Actualizar pantalla', command=self.auto_screen).pack(fill='x', pady=3)
        self.auto_live = tk.BooleanVar(value=False)
        self.auto_immediate = tk.BooleanVar(value=False)
        ttk.Checkbutton(screen, text='Vista en vivo (cada 2 s)', variable=self.auto_live, command=self.auto_screen).pack(anchor='w')
        ttk.Checkbutton(screen, text='Ejecutar gestos al grabarlos', variable=self.auto_immediate).pack(anchor='w')
        self.auto_table = self._table(editor, ('Acción', 'Parámetros', 'Espera'), 9)
        self.auto_table.bind('<Double-1>', lambda e: self.auto_edit(True))
        row = self.row(editor)
        self.auto_repeats = tk.StringVar(value='1'); self.auto_loop_delay = tk.StringVar(value='1')
        self.auto_infinite = tk.BooleanVar(value=False)
        ttk.Label(row, text='Ciclos').pack(side='left')
        ttk.Spinbox(row, from_=1, to=10000, textvariable=self.auto_repeats, width=5).pack(side='left')
        ttk.Label(row, text='Pausa (s)').pack(side='left', padx=4)
        ttk.Spinbox(row, from_=0, to=3600, textvariable=self.auto_loop_delay, width=5).pack(side='left')
        ttk.Checkbutton(row, text='Bucle infinito', variable=self.auto_infinite).pack(side='left', padx=4)
        row = self.row(editor, pady=4)
        ttk.Button(row, text='▶ Ejecutar secuencia', style='Accent.TButton', command=self.auto_run).pack(side='left')
        ttk.Button(row, text='■ Detener', style='Danger.TButton', command=self.auto_cancel).pack(side='left', padx=5)
        ttk.Button(row, text='▶ Probar paso', command=lambda:self.auto_run(True)).pack(side='left', padx=3)
        self.auto_out = self.output(f, height=5)
        self.after(100, self.auto_drain)

    def auto_render(self):
        self.auto_table.delete(*self.auto_table.get_children())
        for index, step in enumerate(self.auto_steps):
            self.auto_table.insert('', 'end', iid=str(index), values=(('▶ ' if step.enabled else '○ ') + SCHEMA[step.type][0], step.summary(), step.delay))

    def auto_selected(self):
        selected = self.auto_table.selection()
        return int(selected[0]) if selected else None

    def auto_edit(self, editing=False):
        if self.auto_running:
            return self.toast('Detén la secuencia antes de editarla.', 'warning')
        index = self.auto_selected() if editing else None
        if editing and index is None:
            return
        old = self.auto_steps[index] if index is not None else None
        dialog = tk.Toplevel(self); dialog.title('Editar paso' if old else 'Nuevo paso'); dialog.configure(bg=self.C['BG']); dialog.transient(self)
        dialog.geometry('510x600'); dialog.grab_set()
        kind = tk.StringVar(value=SCHEMA[old.type][0] if old else SCHEMA['tap'][0])
        ttk.Label(dialog, text='Acción').pack(anchor='w', padx=18, pady=8)
        combo = ttk.Combobox(dialog, textvariable=kind, state='readonly', values=[v[0] for v in SCHEMA.values()]);combo.pack(fill='x', padx=18)
        host = ttk.Frame(dialog, padding=18);host.pack(fill='both', expand=True)
        fields = {}
        def rebuild(*args):
            for w in host.winfo_children(): w.destroy()
            fields.clear()
            code = next(k for k,v in SCHEMA.items() if v[0] == kind.get())
            for key, label, field_type, default, *extra in SCHEMA[code][1]:
                value = old.args.get(key,default) if old and old.type==code else default
                ttk.Label(host, text=label).pack(anchor='w', pady=(5,0))
                var=tk.StringVar(value=value);fields[key]=var
                if field_type in ('key','choice') or key=='package':
                    values=KEY_PRESETS if field_type=='key' else extra[0] if field_type=='choice' else [r[0] for r in getattr(self,'_packages',[])]
                    ttk.Combobox(host,textvariable=var,values=values,state='readonly' if field_type=='choice' else 'normal').pack(fill='x')
                else:
                    ttk.Entry(host,textvariable=var).pack(fill='x')
                if key=='folder':
                    ttk.Button(host,text='📂 Elegir carpeta',command=lambda v=var: v.set(filedialog.askdirectory(parent=dialog) or v.get())).pack(anchor='w')
        combo.bind('<<ComboboxSelected>>',rebuild);rebuild()
        delay=tk.StringVar(value=old.delay if old else 1)
        enabled=tk.BooleanVar(value=old.enabled if old else True)
        ttk.Label(dialog,text='Espera tras el paso (segundos)').pack(anchor='w',padx=18)
        ttk.Entry(dialog,textvariable=delay).pack(fill='x',padx=18)
        ttk.Checkbutton(dialog,text='Paso activado',variable=enabled).pack(anchor='w',padx=18,pady=4)
        def save():
            try:
                code=next(k for k,v in SCHEMA.items() if v[0]==kind.get())
                step=validate_step(dict(type=code,args={k:v.get() for k,v in fields.items()},delay=delay.get(),enabled=enabled.get(),note=old.note if old else ''))
                if index is None:self.auto_steps.append(step)
                else:self.auto_steps[index]=step
                self.auto_render();dialog.destroy()
            except Exception as exc: messagebox.showerror('Paso inválido',str(exc),parent=dialog)
        ttk.Button(dialog,text='✓ Guardar paso',style='Accent.TButton',command=save).pack(pady=12)

    def auto_duplicate(self):
        i=self.auto_selected()
        if i is not None and not self.auto_running:
            self.auto_steps.insert(i+1,validate_step(asdict(self.auto_steps[i])));self.auto_render()

    def auto_move(self, direction):
        i=self.auto_selected()
        if i is not None and not self.auto_running and 0 <= i+direction < len(self.auto_steps):
            self.auto_steps[i],self.auto_steps[i+direction]=self.auto_steps[i+direction],self.auto_steps[i]
            self.auto_render();self.auto_table.selection_set(str(i+direction))

    def auto_delete(self):
        i=self.auto_selected()
        if i is not None and not self.auto_running:
            del self.auto_steps[i];self.auto_render()

    def auto_load(self):
        if self.auto_running:return
        path=filedialog.askopenfilename(filetypes=[('Secuencia ADB Automator','*.json')])
        if not path:return
        try:
            data=json.loads(Path(path).read_text(encoding='utf-8'))
            if not isinstance(data,dict) or not isinstance(data.get('steps'),list) or len(data['steps'])>10000:
                raise ValueError('Secuencia inválida o demasiado grande.')
            steps=[validate_step(s) for s in data['steps']]
            cfg=data.get('config',{})
            repeats=int(cfg.get('repeats',1));delay=float(cfg.get('loop_delay',1))
            if not 1<=repeats<=10000 or not math.isfinite(delay) or not 0<=delay<=3600:raise ValueError('Configuración fuera de rango.')
            self.auto_steps=steps;self.auto_repeats.set(repeats);self.auto_loop_delay.set(delay);self.auto_infinite.set(bool(cfg.get('infinite',False)));self.auto_render()
        except Exception as exc:messagebox.showerror('Secuencia',str(exc))

    def auto_save(self):
        path=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('Secuencia','*.json')])
        if path:
            try:
                data=dict(version=1,config=dict(repeats=int(self.auto_repeats.get()),infinite=self.auto_infinite.get(),loop_delay=float(self.auto_loop_delay.get())),steps=[asdict(s) for s in self.auto_steps])
                Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
            except Exception as exc:messagebox.showerror('Guardar secuencia',str(exc))

    def auto_run(self, selected=False):
        if self.auto_running or not self.require_device() or not self.auto_steps:return
        try:
            index=self.auto_selected() if selected else None
            if selected and index is None:return self.toast('Selecciona un paso en la tabla.','warning')
            source=[self.auto_steps[index]] if selected else self.auto_steps
            steps=[validate_step(asdict(s)) for s in source]
            repeats=int(self.auto_repeats.get());delay=float(self.auto_loop_delay.get())
            if not 1<=repeats<=10000 or not math.isfinite(delay) or not 0<=delay<=3600:raise ValueError()
        except Exception:return self.toast('Revisa los ciclos y el tiempo de pausa.','warning')
        if not messagebox.askyesno('Ejecutar secuencia','Se ejecutarán los pasos ACTIVADOS en el teléfono seleccionado, incluidos comandos shell si los hay. Revisa la tabla antes de continuar. ¿Ejecutar?'):return
        serial=self.target();infinite=False if selected else self.auto_infinite.get();repeats=1 if selected else repeats;self.auto_stop.clear();self.auto_running=True
        self.auto_backend=AutomationBackend(self,self.auto_stop)
        def work():
            try:
                cycle=0
                while not self.auto_stop.is_set() and not self._closing:
                    cycle+=1;self.auto_queue.put(('log',f'▶ Ciclo {cycle}'))
                    for i,step in enumerate(steps):
                        if self.auto_stop.is_set() or self._closing:break
                        if not step.enabled:continue
                        self.auto_queue.put(('select',i))
                        self.auto_queue.put(('log',f'Paso {i+1}: {SCHEMA[step.type][0]}'))
                        execute_step(step,serial,lambda text:self.auto_queue.put(('log',text)),lambda:self.auto_stop.is_set() or self._closing,self.auto_backend)
                        interruptible_sleep(step.delay,lambda:self.auto_stop.is_set() or self._closing)
                    if not infinite and cycle>=repeats:break
                    interruptible_sleep(delay,lambda:self.auto_stop.is_set() or self._closing)
                self.auto_queue.put(('log','■ Detenida.' if self.auto_stop.is_set() else '✓ Secuencia completada.'))
            except Exception as exc:self.auto_queue.put(('log','ERROR: '+str(exc)))
            finally:self.auto_queue.put(('done',None))
        threading.Thread(target=work,daemon=True).start()

    def auto_cancel(self):
        self.auto_stop.set()

    def auto_drain(self):
        if self._closing:return
        for _ in range(200):
            try:kind,value=self.auto_queue.get_nowait()
            except __import__('queue').Empty:break
            if kind=='log':self._ext_log(self.auto_out,value)
            elif kind=='select' and self.auto_table.exists(str(value)):self.auto_table.selection_set(str(value));self.auto_table.see(str(value))
            elif kind=='done':self.auto_running=False
        self.after(100,self.auto_drain)

    def auto_screen(self):
        if self.auto_live_job is not None:
            self.after_cancel(self.auto_live_job); self.auto_live_job = None
        if self._closing or self.auto_screen_busy:return
        if not self.require_device():self.auto_live.set(False);return
        if Image is None:return self.toast('Instala Pillow: python -m pip install Pillow','warning')
        serial=self.target();generation=self.screen_generation;self.auto_screen_busy=True
        def done(data):
            self.auto_screen_busy=False
            if serial!=self.target() or generation!=self.screen_generation:return
            with Image.open(io.BytesIO(data)) as original:
                w,h=original.size;image=original.copy();image.thumbnail((max(100,self.auto_canvas.winfo_width()-8),max(100,self.auto_canvas.winfo_height()-8)))
            self.auto_screen_photo=ImageTk.PhotoImage(image)
            self.auto_canvas.delete('all')
            x=(self.auto_canvas.winfo_width()-image.width)//2;y=(self.auto_canvas.winfo_height()-image.height)//2
            self.auto_canvas.create_image(x,y,anchor='nw',image=self.auto_screen_photo)
            self.auto_screen_map=(x,y,image.width,image.height,w,h);self.auto_screen_serial=serial
            if self.auto_live.get():self.auto_live_job=self.after(2000,self.auto_screen)
        def work():
            try:return self.extension_bytes(['exec-out','screencap','-p'],serial)
            except Exception:
                self.auto_screen_busy=False
                raise
        self.background(work,done,self.auto_out)

    def auto_point(self,event):
        m=self.auto_screen_map
        if not m or self.auto_screen_serial!=self.target():return None
        x,y,w,h,dw,dh=m
        if x<=event.x<x+w and y<=event.y<y+h:return int((event.x-x)*dw/w),int((event.y-y)*dh/h)
        return None

    def auto_press(self,event):
        self.auto_gesture=(self.auto_point(event),time.monotonic())

    def auto_release(self,event):
        start,when=getattr(self,'auto_gesture',(None,0));end=self.auto_point(event)
        if not start or not end or self.auto_running:return
        ms=max(100,min(3000,int((time.monotonic()-when)*1000)))
        step=(Step('long_press',dict(x=start[0],y=start[1],ms=ms)) if ms>=600 else Step('tap',dict(x=start[0],y=start[1]))) if math.dist(start,end)<15 else Step('swipe',dict(x1=start[0],y1=start[1],x2=end[0],y2=end[1],ms=ms))
        self.auto_steps.append(step);self.auto_render()
        if self.auto_immediate.get():
            serial=self.target();backend=AutomationBackend(self,threading.Event())
            self.background(lambda:execute_step(step,serial,lambda t:None,lambda:False,backend),lambda _:self.auto_screen(),self.auto_out)

    def magisk_tab(self):
        f=self.sections['magisk']
        self.section(f,'◈ Magisk desde la laptop','Requiere Magisk instalado y permiso de superusuario para ADB. Los cambios de módulos se aplican al reiniciar.')
        row=self.row(f)
        for title,command in [('⟳ Detectar / módulos',self.magisk_refresh),('＋ Instalar módulo ZIP',self.magisk_install),('↻ Reiniciar teléfono',lambda:self.reboot_confirm(['reboot'],'reiniciar tras cambios de Magisk'))]:
            ttk.Button(row,text=title,command=command).pack(side='left',padx=3)
        self.magisk_table=self._table(f,('ID','Nombre','Versión','Estado'),9)
        row=self.row(f)
        for title,action in [('✓ Activar','enable'),('○ Desactivar','disable'),('🗑 Marcar para quitar','remove'),('↺ Cancelar eliminación','unremove')]:
            ttk.Button(row,text=title,command=lambda a=action:self.magisk_action(a)).pack(side='left',padx=3)
        ttk.Button(f,text='✎ Editar system.prop del módulo seleccionado',command=self.magisk_edit).pack(anchor='w',pady=6)
        self.magisk_out=self.output(f,height=6)

    def magisk_root(self,serial,command,timeout=60):
        check=self.run(['shell','su -c '+shlex.quote('id -u')],serial,20).strip()
        if check!='0':raise RuntimeError('No se obtuvo root. Autoriza Shell/ADB en la aplicación Magisk del teléfono.')
        return self.run(['shell','su -c '+shlex.quote(command)],serial,timeout)

    def magisk_refresh(self):
        if not self.require_device():return
        serial=self.target()
        command='''magisk -v || exit; for d in /data/adb/modules/*; do
[ -d "$d" ] || continue
printf '\\n__MODULE__%s\\n' "${d##*/}"
cat "$d/module.prop"
printf '\\n__STATE__'
if [ -f "$d/remove" ]; then echo 'Eliminar al reiniciar'; elif [ -f "$d/disable" ]; then echo 'Desactivado'; else echo 'Activado'; fi
done'''
        def done(out):
            if serial!=self.target():return
            self.magisk_table.delete(*self.magisk_table.get_children());self._ext_log(self.magisk_out,out.split('__MODULE__')[0])
            for block in out.split('__MODULE__')[1:]:
                lines=block.splitlines();ident=lines[0].strip()
                if not re.fullmatch(r'[A-Za-z0-9_.-]+',ident) or ident in ('.','..'):continue
                props={k:v for line in lines[1:] if '=' in line for k,v in [line.split('=',1)]}
                state=next((line[len('__STATE__'):] for line in lines if line.startswith('__STATE__')),'Desconocido')
                self.magisk_table.insert('', 'end',values=(ident,props.get('name',ident),props.get('version','—'),state))
        self.background(lambda:self.magisk_root(serial,command),done,self.magisk_out)

    def magisk_ids(self):
        return [self.magisk_table.item(i,'values')[0] for i in self.magisk_table.selection()]

    def magisk_action(self,action):
        if not self.require_device():return
        ids=self.magisk_ids()
        if not ids:return self.toast('Selecciona uno o varios módulos.','warning')
        if not all(re.fullmatch(r'[A-Za-z0-9_.-]+',i) and i not in ('.','..') for i in ids):return
        names={'enable':'Activar','disable':'Desactivar','remove':'Marcar para eliminar al reiniciar','unremove':'Cancelar eliminación de'}
        if not messagebox.askyesno('Magisk',names[action]+' estos módulos:\n'+'\n'.join(ids)+'\nUn módulo incompatible puede impedir el arranque. ¿Continuar?'):return
        commands=[]
        for ident in ids:
            folder='/data/adb/modules/'+ident
            marker='disable' if action in ('enable','disable') else 'remove'
            op='touch ' if action in ('disable','remove') else 'rm -f '
            commands.append('[ -d '+shlex.quote(folder)+' ] && '+op+shlex.quote(folder+'/'+marker))
        serial=self.target()
        self.background(lambda:self.magisk_root(serial,' && '.join(commands)),lambda out:(self._ext_log(self.magisk_out,out+'\nCambio guardado. Reinicia para aplicarlo.'),self.magisk_refresh() if serial==self.target() else None),self.magisk_out)

    def magisk_install(self):
        if not self.require_device():return
        path=filedialog.askopenfilename(filetypes=[('Módulo Magisk','*.zip')])
        if not path:return
        import zipfile
        try:
            with zipfile.ZipFile(path) as z:
                if 'module.prop' not in z.namelist():raise ValueError('El ZIP no contiene module.prop en la raíz.')
        except Exception as exc:return messagebox.showerror('Módulo inválido',str(exc))
        if not messagebox.askyesno('Instalar módulo','El instalador del módulo ejecutará código como root y puede impedir el arranque. ¿Instalar '+Path(path).name+'?'):return
        serial=self.target();remote='/data/local/tmp/adbtoolkit_module_'+secrets.token_hex(8)+'.zip'
        def work():
            self.magisk_root(serial,'magisk -v')
            try:
                self.run(['push',path,remote],serial,300)
                return self.magisk_root(serial,'magisk --install-module '+shlex.quote(remote),600)
            finally:
                self.run(['shell','rm -f '+shlex.quote(remote)],serial)
        self.background(work,lambda out:(self._ext_log(self.magisk_out,out),self.magisk_refresh() if serial==self.target() else None),self.magisk_out)

    def magisk_edit(self):
        if not self.require_device():return
        ids=self.magisk_ids()
        if len(ids)!=1:return self.toast('Selecciona un solo módulo para editar sus propiedades.','warning')
        ident=ids[0]
        if not re.fullmatch(r'[A-Za-z0-9_.-]+',ident) or ident in ('.','..'):return
        serial=self.target();remote='/data/adb/modules/'+ident+'/system.prop'
        def done(original):
            if serial!=self.target():return
            dialog=tk.Toplevel(self);dialog.title('Magisk / '+ident+' / system.prop');dialog.geometry('700x540');dialog.configure(bg=self.C['BG']);dialog.transient(self)
            ttk.Label(dialog,text='Una propiedad incorrecta puede impedir el arranque. Se exige guardar una copia local antes de escribir.',wraplength=650).pack(padx=12,pady=10)
            editor=tk.Text(dialog,bg=self.C['TEXT_BG'],fg=self.C['TEXT_FG'],insertbackground=self.C['FG'],font=('Consolas',11));editor.pack(fill='both',expand=True,padx=12);editor.insert('1.0',original)
            def save():
                if serial!=self.target():return messagebox.showerror('Magisk','Cambió el dispositivo. Cierra este editor y vuelve a cargar el módulo.',parent=dialog)
                backup=filedialog.asksaveasfilename(parent=dialog,title='Guardar copia de seguridad original',initialfile=ident+'_system.prop.bak')
                if not backup:return
                try:Path(backup).write_text(original,encoding='utf-8')
                except OSError as exc:return messagebox.showerror('Copia de seguridad',str(exc),parent=dialog)
                content=editor.get('1.0','end-1c')
                if not messagebox.askyesno('Magisk','¿Sobrescribir system.prop de '+ident+'? Copia guardada en '+backup,parent=dialog):return
                def work():
                    current=self.magisk_root(serial,'if [ -f '+shlex.quote(remote)+' ]; then cat '+shlex.quote(remote)+'; fi')
                    if current!=original:raise RuntimeError('El archivo cambió en el teléfono. Recarga antes de editar.')
                    temp='/data/local/tmp/adbtoolkit_prop_'+secrets.token_hex(8)
                    with tempfile.TemporaryDirectory() as folder:
                        local=Path(folder)/'system.prop';local.write_text(content,encoding='utf-8')
                        try:
                            self.run(['push',str(local),temp],serial)
                            return self.magisk_root(serial,'cat '+shlex.quote(temp)+' > '+shlex.quote(remote)+' && chmod 644 '+shlex.quote(remote))
                        finally:self.run(['shell','rm -f '+shlex.quote(temp)],serial)
                self.background(work,lambda out:self._ext_log(self.magisk_out,'system.prop actualizado. Reinicia para aplicar.'),self.magisk_out);dialog.destroy()
            ttk.Button(dialog,text='💾 Guardar con copia de seguridad',command=save).pack(pady=10)
        self.background(lambda:self.magisk_root(serial,'if [ -f '+shlex.quote(remote)+' ]; then cat '+shlex.quote(remote)+'; fi'),done,self.magisk_out)

    def gallery_tab(self):
        f=self.sections['galeria']
        self.section(f,'▧ Galería del teléfono','Explora DCIM, Pictures y Download. Selecciona una imagen para verla y descargarla.')
        row=self.row(f)
        ttk.Button(row,text='⟳ Buscar imágenes',style='Accent.TButton',command=self.gallery_scan).pack(side='left')
        ttk.Button(row,text='⬇ Descargar selección',command=lambda:self.media_download(False)).pack(side='left',padx=5)
        self.gallery_filter=tk.StringVar();ttk.Entry(row,textvariable=self.gallery_filter).pack(side='left',fill='x',expand=True)
        self.gallery_filter.trace_add('write',lambda *a:self.gallery_render())
        split=ttk.Panedwindow(f,orient='horizontal');split.pack(fill='both',expand=True,pady=8)
        left=ttk.Frame(split);right=ttk.Frame(split);split.add(left,weight=2);split.add(right,weight=3)
        self.gallery_table=self._table(left,('Imagen','Carpeta'),12)
        self.gallery_table.bind('<<TreeviewSelect>>',self.gallery_preview)
        self.gallery_preview_label=tk.Label(right,text='▧\nSelecciona una imagen',bg=self.C['TEXT_BG'],fg=self.C['FG_DIM'],font=('Segoe UI',15))
        self.gallery_preview_label.pack(fill='both',expand=True)
        self.gallery_out=self.output(f,height=4)

    def gallery_scan(self):
        if not self.require_device():return
        serial=self.target()
        command="find /sdcard/DCIM /sdcard/Pictures /sdcard/Download -type f \\( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' -o -iname '*.gif' -o -iname '*.bmp' -o -iname '*.heic' \\) -print0 2>/dev/null; true"
        def done(out):
            if serial!=self.target():return
            self.gallery_serial=serial
            self.gallery_rows=sorted(set(p for p in out.decode('utf-8','replace').split('\0') if p.startswith('/sdcard/')))
            self.gallery_render();self._ext_log(self.gallery_out,f'{len(self.gallery_rows)} imágenes accesibles encontradas. HEIC requiere un visor/códec compatible.')
        self.background(lambda:self.extension_bytes(['shell',command],serial,timeout=120),done,self.gallery_out)

    def gallery_render(self):
        self.gallery_table.delete(*self.gallery_table.get_children())
        query=self.gallery_filter.get().casefold()
        for index,path in enumerate(self.gallery_rows):
            if query in path.casefold():self.gallery_table.insert('', 'end',iid=str(index),values=(posixpath.basename(path),posixpath.dirname(path)))

    def gallery_preview(self,event=None):
        selection=self.gallery_table.selection()
        if not selection:return
        if Image is None:return self.toast('Para la vista previa instala Pillow: python -m pip install Pillow','warning')
        if getattr(self,'gallery_serial',None)!=self.target():return
        serial=self.target();path=self.gallery_rows[int(selection[0])]
        self.gallery_generation+=1;generation=self.gallery_generation
        w=max(200,self.gallery_preview_label.winfo_width()-12);h=max(200,self.gallery_preview_label.winfo_height()-12)
        def work():
            # Check remote size before buffering a full image.
            size=self.run(['shell','stat -c %s '+shlex.quote(path)],serial).strip()
            if not size.isdigit() or int(size)>50*1024*1024:raise ValueError('Vista previa limitada a imágenes de hasta 50 MB. Puedes descargar el original.')
            data=self.extension_bytes(['exec-out','cat',path],serial)
            with Image.open(io.BytesIO(data)) as source:
                image=ImageOps.exif_transpose(source);image.thumbnail((w,h));return image.copy()
        def done(image):
            if generation!=self.gallery_generation or serial!=self.target():return
            self.gallery_photo=ImageTk.PhotoImage(image);self.gallery_preview_label.configure(image=self.gallery_photo,text='')
        self.background(work,done,self.gallery_out)

    def recovery_tab(self):
        f=self.sections['recuperacion']
        self.section(f,'↺ Recuperar archivos accesibles','Rescata copias aún presentes en papeleras; los originales del teléfono no se modifican.')
        ttk.Label(f,text='ADB no permite recuperar de forma fiable datos ya eliminados de la memoria interna cifrada. Esta búsqueda solo muestra archivos que todavía existen y que ADB puede leer. Las papeleras privadas o de la nube se restauran desde su propia app.',wraplength=900,style='Sub.TLabel').pack(anchor='w',pady=8)
        row=self.row(f)
        ttk.Button(row,text='🔎 Buscar en papeleras accesibles',style='Accent.TButton',command=self.recovery_scan).pack(side='left')
        ttk.Button(row,text='⬇ Recuperar selección a la laptop',command=lambda:self.media_download(True)).pack(side='left',padx=5)
        ttk.Button(row,text='📂 Explorar copias existentes',command=lambda:self.show_section('archivos')).pack(side='left')
        self.recovery_table=self._table(f,('Archivo encontrado','Ubicación / papelera'),12)
        self.recovery_rows=[]
        self.recovery_out=self.output(f,height=5)

    def recovery_scan(self):
        if not self.require_device():return
        serial=self.target()
        # No raw partition reads, undelete claims, or writes to phone storage.
        command="find /sdcard/ -type f \\( -iname '.trashed-*' -o -ipath '*/.trash/*' -o -ipath '*/.trash-*/*' -o -ipath '*/.recycle/*' -o -ipath '*/.recyclebin/*' -o -ipath '*/.recycle_bin/*' \\) -print0 2>/dev/null; true"
        def done(out):
            if serial!=self.target():return
            self.recovery_serial=serial
            self.recovery_rows=sorted(set(p for p in out.decode('utf-8','replace').split('\0') if p.startswith('/sdcard/')))
            self.recovery_table.delete(*self.recovery_table.get_children())
            for i,path in enumerate(self.recovery_rows):self.recovery_table.insert('', 'end',iid=str(i),values=(posixpath.basename(path),posixpath.dirname(path)))
            self._ext_log(self.recovery_out,f'{len(self.recovery_rows)} archivos existentes encontrados en ubicaciones de papelera accesibles. No incluye papeleras privadas o archivos eliminados definitivamente. Si no aparece lo que buscas, revisa la papelera de Fotos, Galería y Files en el teléfono.')
        self.background(lambda:self.extension_bytes(['shell',command],serial,timeout=180),done,self.recovery_out)

    def media_download(self,recovery=False):
        table=self.recovery_table if recovery else self.gallery_table
        rows=self.recovery_rows if recovery else self.gallery_rows
        output=self.recovery_out if recovery else self.gallery_out
        serial=getattr(self,'recovery_serial' if recovery else 'gallery_serial',None)
        if not serial or serial!=self.target():return self.toast('Actualiza la lista para el dispositivo actual.','warning')
        selected=table.selection()
        if not selected:return self.toast('Selecciona uno o varios archivos.','warning')
        folder=filedialog.askdirectory(title='Guardar archivos en la laptop')
        if not folder:return
        paths=[rows[int(i)] for i in selected]
        def work():
            results=[]
            for remote in paths:
                name=posixpath.basename(remote)
                if recovery:name=re.sub(r'^\.trashed-\d+-','',name)
                if name in ('','.','..') or '/' in name or '\\' in name:name='archivo_'+secrets.token_hex(8)
                # Exclusive creation avoids overwriting existing local backups.
                destination=Path(folder)/name;counter=1
                while True:
                    try:
                        with destination.open('xb'):pass
                        break
                    except FileExistsError:
                        destination=Path(folder)/(Path(name).stem+f'_{counter}'+Path(name).suffix);counter+=1
                try:
                    self.run(['pull',remote,str(destination)],serial,900)
                    results.append('Guardado: '+str(destination))
                except Exception as exc:
                    destination.unlink(missing_ok=True);results.append('ERROR '+remote+': '+str(exc))
            return '\n'.join(results)
        self.background(work,lambda text:self._ext_log(output,text),output)

    def extensions_device_changed(self):
        self.auto_cancel();self.auto_live.set(False);self.screen_generation+=1
        if self.auto_live_job is not None:
            self.after_cancel(self.auto_live_job);self.auto_live_job=None
        self.gallery_generation+=1;self.auto_screen_map=None;self.auto_screen_serial=None
        self.gallery_rows=[];self.gallery_render();self.recovery_rows=[]
        self.recovery_table.delete(*self.recovery_table.get_children());self.magisk_table.delete(*self.magisk_table.get_children())
        self.gallery_preview_label.configure(image='',text='Selecciona una imagen del dispositivo actual')
        self.auto_canvas.delete('all');self.auto_canvas.create_text(120,100,text='Actualiza la pantalla\ndel dispositivo actual.',fill=self.C['FG_DIM'])
