"""真实HTTP入口契约，实际终端投递仅mock。"""
import http.client
import json
from unittest.mock import patch
from tests.test_mirror_server import Base, KEY, srv
import tower_app.features.web.chat.mirror_send_receipts as receipt

PANE=dict(id='w9:p1',sid='fixture-route',agent='claude',name='fixture',terminal_id='term')


class RoutesTest(Base):
    def setUp(self):
        super().setUp();receipt.clear()
        self.enterContext(patch.object(srv.sess,'sessions',return_value=[('fixture',[PANE])]))
        self.enterContext(patch.object(srv.sess,'transcript_path',return_value='fixture-path'))
        self.enterContext(patch.object(srv.sess,'_messages',return_value=[]))
        self.send=self.enterContext(patch.object(srv.sess,'send',return_value=(202,'legacy')))

    def post(self, headers=None, body=None, token=None):
        conn=http.client.HTTPConnection(self.host,timeout=5)
        h={'Origin':'http://'+self.host,'X-Board-Token':token or srv.csrf(KEY),'Content-Type':'application/json',**(headers or {})}
        conn.request('POST','/s/w9%3Ap1/send',json.dumps(body or {'text':'原文 <& password=secret'}),h)
        r=conn.getresponse();out=r.status,r.read().decode(),dict(r.getheaders());conn.close();return out

    def headers(self,rid='request-fixture-01'):
        return {'X-Send-Id':rid,'X-Send-Identity':receipt.identity(PANE)}

    def test_header_metadata_new_and_legacy_clients_accepted(self):
        for headers in [None,self.headers()]:
            code,text,h=self.post(headers)
            self.assertEqual((code,text),(202,receipt.ACCEPTED))
            self.assertIn('X-Raw',h)
            if headers:self.assertEqual(h['X-Send-Id'],'request-fixture-01')
        self.assertEqual(self.send.call_count,2)

    def test_forged_identity_malformed_id_csrf_and_body_do_not_send(self):
        for headers,body,token,code in [({**self.headers(),'X-Send-Identity':'bad'},None,None,409),
                (self.headers('x'*81),None,None,400),(self.headers(),None,'wrong',403),
                (self.headers(),{'text':42},None,400)]:
            self.assertEqual(self.post(headers,body,token)[0],code)
        self.send.assert_not_called()

    def test_504_keeps_unknown_not_failed_and_never_retries(self):
        self.send.return_value=(504,'uncertain')
        code,text,h=self.post(self.headers())
        self.assertEqual(code,504);self.assertEqual(h['X-Send-State'],'unknown')
        self.assertIn('不要自动重试',text);self.send.assert_called_once()

    def test_identity_rotation_after_render_rejects_stale_request(self):
        headers = self.headers('request-rotated-identity')
        current = dict(PANE, sid='fixture-new-session')
        with patch.object(srv.sess, 'sessions', return_value=[('fixture', [current])]):
            code, text, _ = self.post(headers)
        self.assertEqual(code, 409)
        self.assertIn('身份已变化', text)
        self.send.assert_not_called()

    def test_send_dismiss_route_clears_receipt_and_validates_identity(self):
        self.post(self.headers('request-dismiss-01'))
        self.assertEqual(len(receipt.snapshot(PANE)), 1)
        conn = http.client.HTTPConnection(self.host, timeout=5)
        h = {'Origin': 'http://' + self.host, 'X-Board-Token': srv.csrf(KEY), 'Content-Type': 'application/json',
             'X-Send-Identity': receipt.identity(PANE)}
        conn.request('POST', '/s/w9%3Ap1/send-dismiss', json.dumps({'id': 'request-dismiss-01'}), h)
        r = conn.getresponse(); body = r.read().decode(); conn.close()
        self.assertEqual(r.status, 200, body)
        self.assertEqual(receipt.snapshot(PANE), [])
        # 身份不匹配拒清
        self.post(self.headers('request-dismiss-02'))
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request('POST', '/s/w9%3Ap1/send-dismiss', json.dumps({'id': 'request-dismiss-02'}),
                     {**h, 'X-Send-Identity': 'wrong'})
        r = conn.getresponse(); r.read(); conn.close()
        self.assertEqual(r.status, 409)
        self.assertEqual(len(receipt.snapshot(PANE)), 1)
