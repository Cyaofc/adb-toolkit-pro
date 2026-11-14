import threading
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
import tempfile
from adb_automation_core import execute_step
from adb_toolkit_extensions import validate_step, ToolkitExtensions

class AutomationTests(unittest.TestCase):
    def test_imported_text_is_shell_quoted(self):
        backend=Mock()
        step=validate_step(dict(type='text',args={'text':'hello; $(id)'}))
        execute_step(step,'phone',lambda t:None,lambda:False,backend)
        backend.shell.assert_called_once_with('phone',"input text 'hello;%s$(id)'")

    def test_tap_text_uses_matching_coordinates(self):
        backend=Mock();backend.find.return_value=(100,200)
        step=validate_step(dict(type='tap_text',args={'query':'Aceptar','timeout':1}))
        execute_step(step,'phone',lambda t:None,lambda:False,backend)
        backend.shell.assert_called_once_with('phone','input tap 100 200')

    def test_nonfinite_delay_rejected(self):
        with self.assertRaises(ValueError):validate_step(dict(type='wait',args={'seconds':1},delay=float('inf')))

    def test_negative_coordinate_rejected(self):
        with self.assertRaises(ValueError):validate_step(dict(type='tap',args={'x':-1,'y':1}))

    def test_wait_is_interruptible(self):
        step=validate_step(dict(type='wait',args={'seconds':3600}))
        execute_step(step,'phone',lambda t:None,lambda:True,Mock())

class PhoneOperationsTests(unittest.TestCase):
    def test_magisk_requires_root_before_modification(self):
        app=ToolkitExtensions();app.run=Mock(return_value='2000')
        with self.assertRaises(RuntimeError):app.magisk_root('phone','touch /data/adb/modules/test/disable')
        self.assertEqual(app.run.call_count,1)

    def test_recovery_only_pulls_and_preserves_existing_backup(self):
        app=ToolkitExtensions();app.target=lambda:'phone';app.recovery_serial='phone'
        app.recovery_rows=['/sdcard/DCIM/.trashed-123-photo.jpg']
        app.recovery_table=Mock();app.recovery_table.selection.return_value=['0']
        app.recovery_out=Mock();app.run=Mock(return_value='Success')
        app.background=lambda work,done,output:done(work())
        with tempfile.TemporaryDirectory() as folder:
            existing=Path(folder)/'photo.jpg';existing.write_text('original')
            with patch('adb_toolkit_extensions.filedialog.askdirectory',return_value=folder):app.media_download(True)
            self.assertEqual(existing.read_text(),'original')
            app.run.assert_called_once_with(['pull','/sdcard/DCIM/.trashed-123-photo.jpg',str(Path(folder)/'photo_1.jpg')],'phone',900)

if __name__=='__main__':unittest.main()
