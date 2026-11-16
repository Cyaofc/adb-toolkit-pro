import json
import tempfile
import unittest
from pathlib import Path
from adb_device_passport import PassportStore, parse_snapshot, validate_details, margin, html_report

PROPS='[ro.product.model]: [Equipo de prueba]\n[ro.product.manufacturer]: [Pruebas]\n[ro.build.version.release]: [16]\n[ro.build.version.sdk]: [36]'
BATTERY='  level: 25\n  scale: 50\n  status: 2\n  health: 2\n  temperature: 280\n'
DISK='Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/test 100000 40000 60000 40% /data'

class ParsingTests(unittest.TestCase):
    def test_battery_uses_reported_scale(self):
        data=parse_snapshot('a',PROPS,BATTERY,DISK)
        self.assertEqual(data['battery_level'],50)
        self.assertEqual(data['temperature_c'],28)
        self.assertEqual(data['battery_status'],'Cargando')
        self.assertEqual(data['storage']['used_percent'],40)
        self.assertEqual(data['storage']['free_kib'],60000)

    def test_missing_battery_is_unknown_not_zero(self):
        data=parse_snapshot('a',PROPS,'level: 0')
        self.assertIsNone(data['battery_level'])
        self.assertIsNone(data['storage'])
        self.assertEqual(data['battery_health'],'No informado')

    def test_battery_health_is_not_capacity_percentage(self):
        data=parse_snapshot('a',PROPS,BATTERY)
        self.assertEqual(data['battery_health'],'Buena (estado Android)')
        self.assertNotIn('battery_health_percent',data)

    def test_nonfinite_money_is_rejected(self):
        for value in ('nan','inf','-1'):
            with self.subTest(value=value),self.assertRaises(ValueError):validate_details({'value':value})

    def test_zero_valuation_has_no_margin(self):
        self.assertIsNone(margin({'value':0,'cost':20}))
        self.assertEqual(margin({'value':100,'cost':25}),75)
        self.assertIsNone(margin({'value':100,'cost':None}))

    def test_manual_tests_default_to_untried(self):
        details=validate_details({})
        self.assertEqual(set(details['tests'].values()),{'Sin probar'})
        with self.assertRaises(ValueError):validate_details({'tests':{'Pantalla':'aprobado automático'}})

class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'passports.sqlite3';self.store=PassportStore(self.path)
    def tearDown(self):self.temp.cleanup()

    def test_snapshot_and_event_survive_restart(self):
        self.store.snapshot(parse_snapshot('one',PROPS,BATTERY,DISK))
        reopened=PassportStore(self.path).record('one')
        self.assertEqual(len(reopened['snapshots']),1)
        self.assertEqual(reopened['events'][0]['kind'],'Lectura ADB')

    def test_phones_remain_separate(self):
        for serial in ('one','two'):self.store.snapshot(parse_snapshot(serial,PROPS))
        self.store.details('one',{'location':'Banco 1','tests':{'Pantalla':'Falla'}})
        self.assertEqual(self.store.record('one')['metadata']['location'],'Banco 1')
        self.assertEqual(self.store.record('two')['metadata'],{})

    def test_only_valuation_changes_add_chart_observations(self):
        self.store.snapshot(parse_snapshot('one',PROPS))
        details={'value':100,'cost':25,'currency':'MXN'}
        self.store.details('one',details)
        self.store.details('one',dict(details,notes='Una nota'))
        self.assertEqual(len(self.store.record('one')['valuations']),1)
        self.store.details('one',dict(details,currency='USD'))
        self.assertEqual(len(self.store.record('one')['valuations']),2)

    def test_evaluation_requires_existing_ficha(self):
        with self.assertRaises(ValueError):self.store.details('missing',{'value':100})
        self.assertEqual(self.store.serials(),[])

    def test_report_escapes_operator_text(self):
        self.store.snapshot(parse_snapshot('one',PROPS))
        self.store.details('one',{'notes':'<script>alert(1)</script>'})
        record=self.store.record('one');report=html_report(record)
        self.assertNotIn('<script>',report)
        self.assertIn('&lt;script&gt;',report)
        self.assertEqual(json.loads(json.dumps(record))['serial'],'one')

if __name__=='__main__':unittest.main()
