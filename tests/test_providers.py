import json
import os
import unittest
from unittest.mock import patch

from control_plane.ai.advisor import run
from control_plane.ai.providers import Bedrock, Gemini, Ollama, HTTPFailure, Limits, configured
from tests.test_advisor import answer, client, record


def gemini(value):
    return {"candidates":[{"content":{"parts":[{"text":json.dumps(value)}]},"finishReason":"STOP"}],
            "usageMetadata":{"promptTokenCount":100,"candidatesTokenCount":75,"thoughtsTokenCount":25}}


def local(value):
    return dict(done=True,done_reason="stop",prompt_eval_count=100,eval_count=70,
                message={"content":json.dumps(value)})


@patch.dict(os.environ, GEMINI_API_KEY="dummy-test-only", AI_PROVIDERS="gemini,ollama",
            GEMINI_MODEL="gemini-test",OLLAMA_MODEL="local:small",GEMINI_USD_PER_MILLION="1,2")
@patch("control_plane.ai.providers.post")
class ProviderTests(unittest.TestCase):
    def check(self, providers=None):
        return run(configured() if providers is None else providers,record(),[record("past",50)])

    def test_prices(self,post):
        post.return_value=gemini(answer())
        report=self.check()
        self.assertEqual(report["usage"]["provider"],"gemini")
        self.assertEqual(report["usage"]["estimatedUSD"],.0003)
        self.assertNotIn("dummy-test-only",json.dumps(report))
        self.assertNotIn("dummy-test-only",post.call_args.args[1])

    def test_local_fallback(self,post):
        post.side_effect=[HTTPFailure(429),TimeoutError(),{"model_info":{"architecture":"x"}},local(answer())]
        report=self.check()
        self.assertEqual(report["status"],"advisory")
        self.assertEqual([a["status"] for a in report["usage"]["attempts"]],
                         ["throttled","unavailable","validated"])
        self.assertIsNone(report["usage"]["estimatedUSD"])
        self.assertEqual(post.call_args.args[0].host,"127.0.0.1")

    def test_unsafe_and_bad_json(self,post):
        post.side_effect=[gemini(dict(answer(),recommendation="delete-cluster")),
                          {"model_info":{"architecture":"x"}},local([])]
        report=self.check()
        self.assertEqual(report["status"],"fallback")
        self.assertFalse(report["executionAuthorized"])
        self.assertEqual(report["usage"]["outputTokens"],170)

    def test_remote_ollama_rejected(self,post):
        post.return_value={"remote_host":"example","model_info":{"x":1}}
        self.assertEqual(self.check([Ollama("alias")])["status"],"fallback")
        self.assertEqual(post.call_count,1)

    def test_missing_credentials(self,post):
        with patch.dict(os.environ,GEMINI_API_KEY=""):
            self.assertEqual(self.check([Gemini("gemini-test")])["reason"],"unavailable")
        post.assert_not_called()

    def test_budget_and_grounding(self,post):
        short=Limits(1,0,10)
        post.return_value=gemini(answer())
        self.assertEqual(self.check([Gemini("gemini-test",short)])["reason"],"invalid")
        self.assertEqual(self.check([Gemini("gemini-test",Limits(1,0,100,20))])["reason"],"invalid")
        self.assertEqual(post.call_count,1)
        report=run([Bedrock(client(answer()))],record(),[])
        self.assertEqual(report["reason"],"invalid")

    def test_deadline(self,post):
        report=run(configured(),record(),[],remaining=lambda:1)
        self.assertEqual(report["reason"],"deadline")
        post.assert_not_called()

    def test_no_implicit_remote_fallback(self,post):
        with patch.dict(os.environ,AI_PROVIDERS="ollama",OLLAMA_TIMEOUT="2",OLLAMA_RETRIES="0"):
            post.side_effect=ConnectionRefusedError()
            self.assertEqual(self.check()["reason"],"unavailable")
            self.assertEqual(post.call_args.args[0].timeout,2)
            self.assertEqual(post.call_count,1)
