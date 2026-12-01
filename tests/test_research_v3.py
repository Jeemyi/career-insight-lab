import os, tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from server import Repository, create_app, perform, JobInput
from research_engine import parse_response, utc, prompt_stage, RULES

ENV={'CAREER_ACCESS_TOKEN':'test-'+('x'*40),'OPENAI_API_KEY':'fake-only','OPENAI_MODEL':'test-model','RESEARCH_DAILY_LIMIT':'5'}
JOB={'id':'kofia-123','company':'A자산운용','title':'운용지원 신입','url':'https://example.com/job','signature':'1'}

def fake(prompt):
    return {'text':'확인된 사실 [출처 1]','sources':[{'id':1,'url':'https://example.com','title':'테스트 자료'}],'at':utc(),'usage':{}}

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.repo=Repository(Path(self.tmp.name)/'db.sqlite3');self.env=patch.dict(os.environ,ENV);self.env.start()
    def tearDown(self):self.env.stop();self.tmp.cleanup()
    def test_auth_and_api(self):
        with TestClient(create_app(self.repo,False)) as c:
            self.assertEqual(c.get('/api/config').status_code,401)
            h={'Authorization':'Bearer '+ENV['CAREER_ACCESS_TOKEN']}
            self.assertEqual(c.get('/api/config',headers=h).status_code,200)
            self.assertEqual(c.post('/api/research',json={**JOB,'private_notes':'secret'},headers=h).status_code,422)
            x=c.post('/api/research',json=JOB,headers=h).json();self.assertEqual(x['state'],'queued')
            self.assertEqual(c.post('/api/research',json=JOB,headers=h).json()['id'],x['id'])
            self.assertEqual(c.get('/api/jobs/kofia-123/research',headers=h).json()[0]['id'],x['id'])
            self.assertEqual(c.get('/api/backup').status_code,401)
    def test_four_passes_cache_and_history(self):
        x=self.repo.submit(JOB);calls=[]
        def req(p):calls.append(p);return fake(p)
        perform(self.repo,self.repo.claim(),req);self.assertEqual(len(calls),4)
        report=self.repo.get(x['id'])['result'];self.assertIn('직무·지원 근거 조사',report['markdown'])
        self.assertTrue(self.repo.submit(JOB)['reused'])
        y=self.repo.submit({**JOB,'id':'kofia-124','title':'리스크관리'});perform(self.repo,self.repo.claim(),req)
        self.assertEqual(len(calls),6);self.assertTrue(self.repo.get(y['id'])['result']['company_reused'])
        self.repo.submit(JOB,True);perform(self.repo,self.repo.claim(),req);self.assertEqual(len(calls),10)
        self.assertEqual(len(self.repo.history(JOB['id'])),2)
    def test_force_failure_preserves_old(self):
        x=self.repo.submit(JOB);perform(self.repo,self.repo.claim(),fake)
        y=self.repo.submit(JOB,True);self.repo.claim();self.repo.fail(y['id'],'failure')
        self.assertEqual(self.repo.get(x['id'])['state'],'done');self.assertEqual(self.repo.get(y['id'])['state'],'failed')
    def test_recover_and_persistence(self):
        x=self.repo.submit(JOB);self.repo.claim();self.repo.recover();self.assertEqual(self.repo.get(x['id'])['state'],'failed')
        y=self.repo.submit(JOB);self.assertEqual(Repository(self.repo.path).get(y['id'])['state'],'queued')
    def test_limit(self):
        with patch.dict(os.environ,{'RESEARCH_DAILY_LIMIT':'1'}):
            self.repo.submit(JOB);self.repo.claim()
            from fastapi import HTTPException
            with self.assertRaises(HTTPException):self.repo.submit({**JOB,'id':'other'})
    def test_citations(self):
        x={'status':'completed','output':[{'type':'web_search_call','status':'completed'},{'type':'message','content':[{'type':'output_text','text':'근거','annotations':[{'type':'url_citation','url':'https://example.com','title':'공식 자료','end_index':2}]}]}]}
        self.assertEqual(parse_response(x)['text'],'근거 [출처 1]')
        x['output'][1]['content'][0]['annotations']=[]
        with self.assertRaises(RuntimeError):parse_response(x)
    def test_legacy_question_input_not_forwarded(self):
        p=JobInput(**JOB,questions=["LEGACY_QUESTION_TEST"]).public()
        self.assertNotIn("questions",p)
        self.assertNotIn("LEGACY_QUESTION_TEST",prompt_stage("role",1,{**JOB,"questions":["LEGACY_QUESTION_TEST"]}))
        self.assertIn("문항·양식·글자 수도 조사하지 않는다",RULES)
    def test_no_search_no_result(self):
        with self.assertRaises(RuntimeError):parse_response({'status':'completed','output':[]})
if __name__=='__main__':unittest.main()
