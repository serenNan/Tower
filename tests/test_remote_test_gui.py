import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from tower_app.remote_test import admission,gui,gui_art,policy
from tower_app.remote_test.service import WindowsService

class GuiRefreshTests(unittest.TestCase):
    def controls(self,active=None,enabled=True):
        control=gui.Controls.__new__(gui.Controls)
        control.root=Path('/unused');control.instance='gui';control.window=Mock()
        control.view=Mock();control.enabled=False;control.percent=20;control.closing=False;control.service=Mock()
        control.cleanup_worker=Mock();control.cleanup_worker.is_alive.return_value=True
        control.service.status.return_value={'active':active,'enabled':enabled,'stop_generation':0}
        return control
    def refresh(self,control):
        with patch.object(policy,'heartbeat'):control.refresh()
    def test_real_public_active_derives_test_from_compact_request(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);store=admission.Admission(root,boot='boot',tick=lambda:100)
            policy.heartbeat(root,'gui',boot='boot',tick=100);policy.update(root,enabled=True)
            request={'request_id':'100000-'+'a'*32,'identity_digest':'a'*64,'project_id':'p',
                     'test':'tests/test_x.py::test_中文','timeout':300,'reserve_send_at_utc':100,'reserve_not_after_utc':160}
            record=store.reserve(request,now=100)
            with store.lock():
                value=store.load();value['records'][record['request_id']].pop('test');store.save(value)
            service=WindowsService.__new__(WindowsService);service.root=root;service.store=store
            active=service.status()['active']
            self.assertEqual(active['test'],request['test']);self.assertNotIn('request',active)
    def test_reserved_is_preparing_running_is_running_and_cleaning_is_cleaning(self):
        for phase,expected in [('reserved','准备'),('receiving','准备'),('running','运行'),('cleaning','清理')]:
            with self.subTest(phase=phase):
                control=self.controls({'request_id':'id','phase':phase,'test':'tests/test_x.py'})
                self.refresh(control)
                shown=control.view.show.call_args.kwargs
                self.assertEqual((shown['title'],shown['on'],shown['can_stop']),('分担已打开',True,True))
                self.assertIn(expected,shown['state']);self.assertNotIn('接单',shown['state'])
                control.window.after.assert_called_once()
    def test_missing_test_uses_id_and_ui_error_still_schedules_refresh(self):
        control=self.controls({'request_id':'fallback-id','phase':'reserved'})
        self.refresh(control)
        self.assertIn('fallback-id',control.view.show.call_args.kwargs['state'])
        control=self.controls();control.view.show.side_effect=[RuntimeError('widget unavailable'),None]
        self.refresh(control)
        control.window.after.assert_called_once_with(1000,control.refresh)
    def test_disabled_wording_uses_contribution_not_order_terms(self):
        control=self.controls(enabled=False);self.refresh(control)
        shown=control.view.show.call_args.kwargs
        self.assertEqual((shown['title'],shown['on'],shown['can_stop']),('分担已关闭',False,False));self.assertNotIn('任务',shown['state'])


class RemoteEnableCheckboxTests(unittest.TestCase):
    def test_refresh_syncs_checkbox_so_cpu_drag_does_not_turn_remote_enable_off(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);policy.heartbeat(root,'gui',boot='b',tick=100)
            self.assertTrue(policy.apply_remote_enable(root,grant_age=1,host='claude',sha='a'*64,
                                                       boot='b',tick=101,now=1000.0)['ok'])
            control=gui.Controls.__new__(gui.Controls)
            control.root=root;control.instance='gui';control.window=Mock();control.view=Mock()
            control.messages=Mock();control.closing=False
            control.cleanup_worker=Mock();control.cleanup_worker.is_alive.return_value=True
            control.enabled=False;control.percent=20
            control.service=Mock()
            control.service.status.return_value={'active':None,'enabled':True,'stop_generation':0}
            with patch.object(policy,'heartbeat'):
                control.refresh()
            self.assertTrue(control.enabled)
            control.choose(80)  # 用户只拖 CPU 档位
            saved=policy.read(root)
            self.assertEqual((saved['enabled'],saved['cpu_percent'],saved['manual_off_at']),(True,80,0))
            self.assertEqual(saved['enable_source'],'remote')
            control.toggle()
            self.assertFalse(policy.read(root)['enabled'])
            self.assertFalse(control.view.show.call_args.kwargs['on'])


    def test_changing_limit_right_after_mac_opened_keeps_it_open(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);policy.heartbeat(root,'gui',boot='b',tick=100)
            control=gui.Controls.__new__(gui.Controls);control.root=root;control.view=Mock();control.messages=Mock()
            control.closing=False;control.enabled=False;control.percent=20;control.generation=0
            policy.apply_remote_enable(root,grant_age=1,host='board',sha='a'*64,boot='b',tick=101)
            control.choose(80)  # 窗口还没刷新，画面上仍是关着
            saved=policy.read(root)
            self.assertEqual((saved['enabled'],saved['cpu_percent'],saved['manual_off_at']),(True,80,0))
            self.assertTrue(control.enabled)


class StopTests(unittest.TestCase):
    def control(self):
        control=gui.Controls.__new__(gui.Controls);control.root=Path('/unused');control.instance='gui';control.window=Mock()
        control.view=Mock();control.messages=Mock();control.service=Mock();control.closing=False;control.enabled=True;control.percent=20
        control.service.stop.return_value={'stopped':True}
        return control
    def test_can_stop_while_open_even_if_test_is_not_in_own_record(self):
        control=self.control();control.show({'enabled':True,'active':None})  # 个人测试跑在 Linux 里，这里看不到
        self.assertTrue(control.view.show.call_args.kwargs['can_stop'])
        control.enabled=False;control.show({'enabled':False,'active':None})
        self.assertFalse(control.view.show.call_args.kwargs['can_stop'])
    def test_broken_drawing_does_not_block_stop_or_close(self):
        with patch.object(gui.threading,'Thread') as thread:
            thread.side_effect=lambda target,kwargs=None,**kw:Mock(start=lambda:target(**(kwargs or {})))
            for act in ('stop','close'):
                control=self.control();control.view.show.side_effect=RuntimeError('widget gone')
                with self.assertRaises(RuntimeError):
                    getattr(control,act)()
                control.service.stop.assert_called_once()
            control.wait_closed();control.window.destroy.assert_called_once()


class SingleWindowTests(unittest.TestCase):
    def test_second_copy_exits_and_first_can_be_reopened(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);tk=Mock();box=Mock();opened=[]
            def controls(window,where):
                opened.append(1)
                if len(opened)==1:
                    gui.main(root,minimized=True);gui.main(root)  # 第一个还开着时又来两次
            with patch.dict('sys.modules',{'tkinter':tk,'tkinter.messagebox':box}),patch.object(gui,'Controls',side_effect=controls):
                tk.messagebox=box
                gui.main(root)
                self.assertEqual(len(opened),1);box.showinfo.assert_called_once()
                gui.main(root)
            self.assertEqual(len(opened),2)


class ArtTests(unittest.TestCase):
    """图形是自己拼的 PNG：解开核对像素，圆角外露出底色、边缘有过渡。"""
    def pixels(self,data,width,height):
        import struct,zlib
        self.assertEqual(data[:8],b'\x89PNG\r\n\x1a\n')
        self.assertEqual(struct.unpack('>II',data[16:24]),(width,height))
        size=struct.unpack('>I',data[33:37])[0];raw=zlib.decompress(data[41:41+size]);step=width*3+1
        return lambda x,y:tuple(raw[y*step+1+x*3:y*step+4+x*3])
    def test_card_has_round_corner_border_and_fill(self):
        at=self.pixels(gui_art.card(60,40,10,'#ffffff','#ff0000','#000000'),60,40)
        self.assertEqual((at(0,0),at(30,0),at(30,20),at(0,20)),((0,0,0),(255,0,0),(255,255,255),(255,0,0)))
        self.assertTrue(any(0<at(x,y)[0]<255 for x in range(10) for y in range(10)))
    def test_switch_knob_moves_and_bar_follows_ratio(self):
        for on,left,right in ((False,(255,255,255),(9,9,9)),(True,(9,9,9),(255,255,255))):
            at=self.pixels(gui_art.switch(56,32,on,'#090909','#ffffff','#000000'),56,32)
            self.assertEqual((at(12,16),at(43,16)),(left,right))
        at=self.pixels(gui_art.bar(100,8,.5,'#ffffff','#090909','#000000'),100,8)
        self.assertEqual((at(30,4),at(70,4)),((255,255,255),(9,9,9)))

class MinimizedStartTests(unittest.TestCase):
    def run_main(self,minimized):
        window=Mock()
        tk=Mock();tk.Tk.return_value=window  # Mac 无 tkinter：注入假模块
        with patch.dict('sys.modules',{'tkinter':tk,'tkinter.messagebox':Mock()}),patch.object(gui,'Controls') as controls,tempfile.TemporaryDirectory() as temp:
            gui.main(Path(temp),minimized=minimized)
        controls.assert_called_once();window.mainloop.assert_called_once()
        return window
    def test_minimized_iconifies_after_window_is_built(self):
        self.run_main(True).iconify.assert_called_once()
    def test_default_does_not_iconify(self):
        self.run_main(False).iconify.assert_not_called()
    def test_cli_gui_forwards_minimized_and_cmd_accepts_extra_args(self):
        from tower_app.remote_test import __main__ as entry,deployment_templates
        with patch.object(gui,'main') as run:
            entry.main(['gui','--minimized'])
        run.assert_called_once_with(minimized=True)
        self.assertIn('launch.py" gui %*',deployment_templates.CMD)

class RemoteStatusFieldsTests(unittest.TestCase):
    def test_status_exposes_source_remote_ready_and_manual_off(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);store=admission.Admission(root,boot='boot',tick=lambda:100)
            policy.heartbeat(root,'gui',boot='boot',tick=100)
            service=WindowsService.__new__(WindowsService);service.root=root;service.store=store
            value=service.status()
            self.assertTrue(value['remote_ready']);self.assertEqual(value['enable_source'],'manual')
            self.assertEqual(value['manual_off_at'],0)
            result=service.remote_enable(5,'claude','a'*64)
            self.assertTrue(result['ok']);self.assertEqual(service.status()['enable_source'],'remote')
            policy.heartbeat(root,'gui',boot='boot',tick=10)
            self.assertFalse(service.status()['remote_ready'])
