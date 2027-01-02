"""在Node实际执行草稿存储模型；不接真实终端。"""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"skills/central-hub/scripts"))
import subprocess
import unittest


class StoreTest(unittest.TestCase):
    def run_js(self, body):
        from tower_app.features.web.chat.mirror_ui_send_store import STORE_JS
        env = '''let mem={},fail=false;var sessionStorage={getItem:k=>mem[k]||null,setItem:(k,v)=>{if(fail)throw Error('quota');mem[k]=v},removeItem:k=>delete mem[k],key:i=>Object.keys(mem)[i],get length(){return Object.keys(mem).length}};var note={textContent:''};'''
        r = subprocess.run(['node','-e',env+STORE_JS+body],capture_output=True,text=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr)
        return json.loads(r.stdout)

    def test_capacity_preserves_original_and_expired_unknown(self):
        got=self.run_js("for(let i=0;i<20;i++)scPut('identity',[...(scRead('identity')||[]),{id:''+i,at:1,text:'原文',pane:'p'}]);let rows=scRead('identity');console.log(JSON.stringify([rows.length,rows[0].text,scExpired(rows[0])]));")
        self.assertEqual(got,[20,'原文',True])

    def test_failure_keeps_memory_copy_and_returns_failure(self):
        got=self.run_js("scPut('i',[{id:'x',text:'原文'}]);fail=true;var ok=scPut('i',[{id:'x',text:'原文'},{id:'y',text:'新原文'}]);console.log(JSON.stringify([ok,scRead('i').map(x=>x.text),!!scFault]));")
        self.assertEqual(got,[False,['原文','新原文'],True])

    def test_manual_restore_never_overwrites_new_draft(self):
        got=self.run_js("console.log(JSON.stringify([scCanRestore('new','original'),scCanRestore('','original'),scCanRestore('original','original')]));")
        self.assertEqual(got,[False,True,True])

    def test_full_text_matching_does_not_use_truncated_raw_key(self):
        got=self.run_js("console.log(JSON.stringify([scSameText('x'.repeat(200)+'a','x'.repeat(200)+'b'),scSameText('password=a','password=b')]));")
        self.assertEqual(got,[False,False])

    def test_delivery_receipt_cannot_erase_client_unknown_or_rejection(self):
        got=self.run_js("console.log(JSON.stringify([scReceiptState('unknown','delivered'),scReceiptState('rejected','correlated'),scReceiptState('delivered','correlated')]));")
        self.assertEqual(got,['unknown','rejected','correlated'])

    def test_unknown_only_allows_correlated_receipt_to_override(self):
        got=self.run_js("console.log(JSON.stringify(['requesting','delivered','unknown','rejected',null,'correlated'].map(s=>scReceiptState('unknown',s))));")
        self.assertEqual(got,['unknown','unknown','unknown','unknown','unknown','correlated'])
