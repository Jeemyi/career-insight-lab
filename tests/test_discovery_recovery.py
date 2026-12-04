import io, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from search_collect import (request, main, search_request, SearchResponseError,
    DISCOVERY_GROUPS, DISCOVERY_TOOL_LIMIT, DISCOVERY_OUTPUT_LIMIT)
from test_search_collect import BASE, TODAY, OFF

class DiscoveryRecoveryTests(unittest.TestCase):
    def test_groups_independent(self):
        with patch('search_collect.search_request', side_effect=[
            SearchResponseError('incomplete: max_output_tokens', {'output_tokens':12000}),
            ({'jobs':[BASE],'limitations':''},{OFF},{'output_tokens':100})]) as call:
            result=request(TODAY)
        self.assertIn('error',result[0])
        self.assertEqual(result[0]['usage']['output_tokens'],12000)
        self.assertEqual(result[1]['parsed']['jobs'],[BASE])
        self.assertEqual(call.call_count,2)
        self.assertIn('kofia.or.kr',call.call_args_list[0].args[0])
        self.assertIn('외국계',call.call_args_list[1].args[0])
        self.assertEqual(call.call_args_list[0].args[1:],(DISCOVERY_TOOL_LIMIT,DISCOVERY_OUTPUT_LIMIT))

    def test_incomplete_usage_and_reason(self):
        response={'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},
                  'usage':{'input_tokens':100,'output_tokens':12000,'output_tokens_details':{'reasoning_tokens':500}},
                  'output':[{'type':'web_search_call'}]}
        with patch.dict(os.environ,{'OPENAI_API_KEY':'mock'}), patch('search_collect.urllib.request.urlopen',return_value=io.BytesIO(json.dumps(response).encode())):
            with self.assertRaises(SearchResponseError) as cm: search_request('mock',5,12000)
        self.assertIn('max_output_tokens',str(cm.exception))
        self.assertEqual(cm.exception.usage['reasoning_tokens'],500)
        self.assertEqual(cm.exception.usage['search_calls'],1)

    def test_partial_result_persisted(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'jobs.json'
            # Current date varies in CI; rolling candidate stays eligible for review.
            row=BASE|{'listed_date':'','deadline':'','deadline_kind':'rolling'}
            batches=[{'group':'a','error':'incomplete','usage':{'output_tokens':12000}},
                     {'group':'b','parsed':{'jobs':[row]},'sources':{OFF},'usage':{'output_tokens':500}}]
            with patch('search_collect.DEST',path), patch('search_collect.request',return_value=batches):
                self.assertEqual(main(),0)
            data=json.loads(path.read_text())
            self.assertEqual(len(data['jobs']),1)
            self.assertEqual(data['health']['successful_batches'],1)
            self.assertEqual(data['health']['usage']['output_tokens'],12500)
            self.assertEqual(data['health']['batches'][0]['state'],'failed')

    def test_all_fail_keeps_old_data(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'jobs.json'
            old={'jobs':[{'id':'old','checked_at':'2000-01-01'}],'health':{'last_discovery':'2000-01-01'}}
            path.write_text(json.dumps(old))
            batches=[{'group':g[0],'error':'incomplete','usage':{}} for g in DISCOVERY_GROUPS]
            with patch('search_collect.DEST',path), patch('search_collect.request',return_value=batches):
                self.assertEqual(main(),1)
            data=json.loads(path.read_text())
            self.assertEqual(data['jobs'],old['jobs'])
            self.assertEqual(data['health']['last_discovery'],'2000-01-01')
