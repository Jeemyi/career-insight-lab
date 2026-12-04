import unittest
from datetime import date
from unittest.mock import patch
from posting_enrich import targets_for,apply_results,enrich,company_batches,prompt_for
from search_collect import individual_detail

TODAY=date(2026,12,4); NOW='2026-12-04T09:30:00+09:00'
SRC='https://www.trustonasset.com/?p=55526'
BASE={'id':'one','company':'테스트','title':'부동산 투자 인턴','deadline':'2026-12-06','status':'review','attachments':[],'roles':[]}
ROW={'id':'one','company':'테스트','title':'부동산 투자 인턴','deadline':'2026-12-06','detail_source':SRC,'detail_read':True,'duties':'운용 보조','qualifications':'대졸'}
class EnrichmentTests(unittest.TestCase):
    def test_urls(self):
        self.assertTrue(individual_detail(SRC))
        self.assertTrue(individual_detail('https://www.jobkorea.co.kr/Recruit/GI_Read/123'))
        self.assertFalse(individual_detail('https://financial-junction.com/jobs/calendar'))
        self.assertFalse(individual_detail('https://mba.yonsei.ac.kr/recruitment.do?articleNo=123&mode=download'))
    def test_preserve(self):
        j=dict(BASE)
        self.assertEqual(apply_results([j],[j],{'jobs':[ROW]},{SRC},TODAY,NOW)['improved'],1)
        self.assertEqual(j['id'],'one')
        self.assertEqual(j['status'],'review')
        self.assertEqual(j['posting_details']['qualifications'],'대졸')
        self.assertEqual(j['detail_url'],SRC)
    def test_wrong_date(self):
        j=dict(BASE)
        self.assertEqual(apply_results([j],[j],{'jobs':[dict(ROW,deadline='2026-06-06')]},{SRC},TODAY,NOW)['improved'],0)
        self.assertNotIn('posting_details',j)
    def test_unverified(self):
        j=dict(BASE)
        self.assertEqual(apply_results([j],[j],{'jobs':[ROW]},set(),TODAY,NOW)['improved'],0)
    def test_cooldown(self):
        self.assertFalse(targets_for([dict(BASE,detail_attempted_at=NOW)],TODAY))
        self.assertEqual(len(targets_for([dict(BASE)],TODAY)),1)
    def test_budget(self):
        data={'jobs':[dict(BASE)]}
        with patch('posting_enrich.search_request',return_value=({'jobs':[ROW]},{SRC},{'output_tokens':10})) as call:
            info=enrich(data,TODAY,NOW)
            self.assertEqual(call.call_args.args[1:],(8,7000))
            self.assertEqual(info['improved'],1)
            data['detail_health']=info
            self.assertEqual(enrich(data,TODAY,NOW),info)
            self.assertEqual(call.call_count,1)
    def test_company_batches(self):
        jobs=[dict(BASE,id=str(i),company='회사'+str(i)) for i in range(10)]
        batches=company_batches(jobs)
        self.assertEqual(len(batches),2)
        self.assertEqual(sum(map(len,batches)),6)
        self.assertIn('테스트 채용',prompt_for(TODAY,[BASE]))
    def test_link_without_body(self):
        j=dict(BASE)
        self.assertEqual(apply_results([j],[j],{'jobs':[dict(ROW,detail_read=False)]},{SRC},TODAY,NOW)['new_detail_links'],1)
        self.assertNotIn('posting_details',j)
    def test_expired(self):
        self.assertFalse(targets_for([dict(BASE,deadline='2026-12-03')],TODAY))
    def test_completed(self):
        self.assertFalse(targets_for([dict(BASE,posting_details={'source':SRC,'qualifications':'대졸','duties':'운용'})],TODAY))
