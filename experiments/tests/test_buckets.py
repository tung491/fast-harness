import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import buckets as B  # noqa: E402


def ev(t, ty, **kw):
    return {"t": float(t), "type": ty, **kw}


def trace_two_turns():
    """Turn 0: limiter wait 100, request, TTFT 50, gen 200, tail 5, bash tool 300 ms.
    Turn 1: request, TTFT 40, gen 60, tail 2, no tools."""
    return [
        ev(0, "agent_start"),
        ev(1000, "turn_start", turnIndex=0),
        ev(1010, "rate_limit_wait_start"), ev(1110, "rate_limit_wait_end"),
        ev(1110, "before_provider_request"),
        ev(1112, "message_start", role="assistant"),
        ev(1140, "after_provider_response", status=200),
        ev(1160, "first_token"), ev(1360, "last_token"),
        ev(1365, "message_end", role="assistant", usage={"input": 900, "output": 120, "cacheRead": 0, "cost": 0.001}),
        ev(1370, "tool_execution_start", toolCallId="c1", toolName="bash"),
        ev(1670, "tool_execution_end", toolCallId="c1", toolName="bash"),
        ev(1675, "message_start", role="toolResult"), ev(1676, "message_end", role="toolResult"),
        ev(1700, "turn_end", turnIndex=0),
        ev(1720, "turn_start", turnIndex=1),
        ev(1730, "before_provider_request"),
        ev(1731, "message_start", role="assistant"),
        ev(1735, "after_provider_response", status=200),
        ev(1770, "first_token"), ev(1830, "last_token"),
        ev(1832, "message_end", role="assistant", usage={"input": 1100, "output": 30, "cacheRead": 0, "cost": 0.0005}),
        ev(1850, "turn_end", turnIndex=1),
        ev(1860, "agent_end"),
    ]


class TestBuckets(unittest.TestCase):
    def test_exact_values(self):
        r = B.analyze(trace_two_turns())
        t0, t1 = r["turns"]
        self.assertAlmostEqual(t0["turn_wall_ms"], 700)
        self.assertAlmostEqual(t0["rate_limit_wait_ms"], 100)
        self.assertAlmostEqual(t0["generation_ms"], 200)
        self.assertAlmostEqual(t0["ttft_roundtrip_ms"], 55)   # 50 ttft + 5 tail
        self.assertAlmostEqual(t0["tool_execution_ms"], 300)
        self.assertAlmostEqual(t0["harness_overhead_ms"], 700 - 100 - 200 - 55 - 300)
        self.assertAlmostEqual(t1["generation_ms"], 60)
        self.assertAlmostEqual(t1["ttft_roundtrip_ms"], 42)
        self.assertAlmostEqual(t1["tool_execution_ms"], 0)
        self.assertAlmostEqual(t1["harness_overhead_ms"], 130 - 102)
        s = r["summary"]
        self.assertAlmostEqual(s["between_turn_gap_ms"], 20)
        self.assertEqual(s["input_tokens"], 2000)
        self.assertEqual(s["n_requests"], 2)

    def test_sum_and_nonneg_every_turn(self):
        for row in B.analyze(trace_two_turns())["turns"]:
            vals = [row[f"{k}_ms"] for k in B.BUCKETS]
            self.assertTrue(all(v >= 0 for v in vals))
            self.assertAlmostEqual(sum(vals) + row["rate_limit_wait_ms"], row["turn_wall_ms"], places=9)

    def test_parallel_tools_not_double_counted(self):
        evs = [ev(0, "turn_start"), ev(0, "before_provider_request"), ev(1, "message_start", role="assistant"),
               ev(10, "first_token"), ev(20, "last_token"), ev(21, "message_end", role="assistant"),
               ev(22, "tool_execution_start", toolCallId="a"), ev(23, "tool_execution_start", toolCallId="b"),
               ev(50, "tool_execution_end", toolCallId="a"), ev(80, "tool_execution_end", toolCallId="b"),
               ev(100, "turn_end")]
        row = B.analyze(evs)["turns"][0]
        self.assertAlmostEqual(row["tool_execution_ms"], 58)
        self.assertAlmostEqual(row["generation_ms"] + row["ttft_roundtrip_ms"] + row["tool_execution_ms"]
                               + row["harness_overhead_ms"], 100)

    def test_no_stream_tokens(self):
        evs = [ev(0, "turn_start"), ev(5, "before_provider_request"), ev(6, "message_start", role="assistant"),
               ev(40, "message_end", role="assistant"), ev(45, "turn_end")]
        row = B.analyze(evs)["turns"][0]
        self.assertAlmostEqual(row["generation_ms"], 0)
        self.assertAlmostEqual(row["ttft_roundtrip_ms"], 35)
        self.assertAlmostEqual(row["harness_overhead_ms"], 10)

    def test_429_turn_is_rate_limit_wait(self):
        evs = [ev(0, "turn_start"), ev(1, "before_provider_request"), ev(2, "message_start", role="assistant"),
               ev(30, "after_provider_response", status=429), ev(31, "message_end", role="assistant"),
               ev(32, "turn_end"), ev(2032, "turn_start"), ev(2033, "before_provider_request"),
               ev(2034, "message_start", role="assistant"), ev(2050, "first_token"), ev(2060, "last_token"),
               ev(2061, "message_end", role="assistant"), ev(2070, "turn_end")]
        r = B.analyze(evs)
        self.assertTrue(r["turns"][0]["rate_limited"])
        self.assertAlmostEqual(r["turns"][0]["rate_limit_wait_ms"], 32)
        self.assertAlmostEqual(r["summary"]["rate_limit_wait_ms"], 32 + 2000)
        self.assertEqual(r["summary"]["n_rate_limited_turns"], 1)
        self.assertAlmostEqual(sum(r["summary"]["bucket_totals_ms"].values()), 38)

    def test_overlap_priority_tool_over_generation(self):
        # pathological overlap must still yield an exact, non-negative partition
        evs = [ev(0, "turn_start"), ev(0, "before_provider_request"), ev(0, "message_start", role="assistant"),
               ev(10, "first_token"), ev(60, "tool_execution_start", toolCallId="x"), ev(80, "last_token"),
               ev(90, "message_end", role="assistant"), ev(120, "tool_execution_end", toolCallId="x"),
               ev(130, "turn_end")]
        row = B.analyze(evs)["turns"][0]
        self.assertAlmostEqual(row["tool_execution_ms"], 60)
        self.assertAlmostEqual(row["generation_ms"], 50)
        self.assertAlmostEqual(row["ttft_roundtrip_ms"], 10)
        self.assertAlmostEqual(row["harness_overhead_ms"], 10)


if __name__ == "__main__":
    unittest.main()
