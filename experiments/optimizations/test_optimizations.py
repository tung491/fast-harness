#!/usr/bin/env python3
"""Offline unit tests for fast_harness optimization modules (no Docker, no external network)."""
import base64
import json
import os
import subprocess
import tempfile
import unittest

ROOT = "/Users/tung491/orca/projects/fast_harness"
OPT_DIR = os.path.join(ROOT, "experiments", "optimizations")
DAEMON_PY = os.path.join(OPT_DIR, "container_daemon.py")
PROXY_MJS = os.path.join(ROOT, "experiments", "proxy", "proxy.mjs")
MOCK_MJS = os.path.join(ROOT, "experiments", "mock_provider.mjs")


class TestContainerDaemon(unittest.TestCase):
    def test_daemon_ops_cache_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            f1 = os.path.join(tmp, "hello.py")
            with open(f1, "w") as f:
                f.write("def greet():\n    return 'fast_harness_magic'\n")
            env = {**os.environ, "FH_WARM_CACHE": "1", "FH_WARM_INDEX": "1", "FH_REMOTE_CWD": tmp}
            proc = subprocess.Popen(
                ["python3", "-u", DAEMON_PY, tmp],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                text=True,
            )

            def rpc(obj):
                proc.stdin.write(json.dumps(obj) + "\n")
                proc.stdin.flush()
                chunks = []
                while True:
                    line = proc.stdout.readline()
                    self.assertTrue(line, "daemon closed stdout unexpectedly")
                    msg = json.loads(line)
                    if msg.get("stream"):
                        chunks.append(base64.b64decode(msg["b64"]).decode("utf-8", errors="replace"))
                        continue
                    return msg, "".join(chunks)

            try:
                res, _ = rpc({"id": 1, "op": "ping"})
                self.assertTrue(res["ok"])
                self.assertEqual(res["indexed_files"], 1)

                r1, _ = rpc({"id": 2, "op": "read_file", "path": f1})
                self.assertTrue(r1["ok"])
                self.assertFalse(r1["cache_hit"])

                r2, _ = rpc({"id": 3, "op": "read_file", "path": f1})
                self.assertTrue(r2["ok"])
                self.assertTrue(r2["cache_hit"])

                s1, _ = rpc({"id": 4, "op": "warm_search", "query": "fast_harness_magic"})
                self.assertTrue(s1["ok"])
                self.assertEqual(len(s1["matches"]), 1)

                w1, _ = rpc({
                    "id": 5,
                    "op": "write_file",
                    "path": f1,
                    "b64": base64.b64encode(b"def greet():\n    return 'updated_token'\n").decode("ascii"),
                })
                self.assertTrue(w1["ok"])

                s2, _ = rpc({"id": 6, "op": "warm_search", "query": "updated_token"})
                self.assertEqual(len(s2["matches"]), 1)

                # Persistent bash preserves shell state across calls
                b1, _ = rpc({"id": 7, "op": "bash", "command": "export FH_TEST_VAR=ok42", "cwd": tmp, "persistent": True})
                self.assertEqual(b1["exitCode"], 0)
                self.assertTrue(b1["persistent_shell"])
                b2, out2 = rpc({"id": 8, "op": "bash", "command": "echo $FH_TEST_VAR", "cwd": tmp, "persistent": True})
                self.assertEqual(b2["exitCode"], 0)
                self.assertIn("ok42", out2)

                # Persistent bash redirects stdin from /dev/null so `cat` returns immediately and doesn't consume marker
                b_cat, _ = rpc({"id": 9, "op": "bash", "command": "cat", "cwd": tmp, "persistent": True, "timeout": 3})
                self.assertEqual(b_cat["exitCode"], 0)
                b_after, out_after = rpc({"id": 10, "op": "bash", "command": "echo still_alive", "cwd": tmp, "persistent": True})
                self.assertEqual(b_after["exitCode"], 0)
                self.assertIn("still_alive", out_after)

                proc.stdin.write(json.dumps({"id": 11, "op": "shutdown"}) + "\n")
                proc.stdin.flush()
            finally:
                proc.kill()
                proc.wait()
                for s in (proc.stdin, proc.stdout, proc.stderr):
                    if s:
                        s.close()


class TestTSHelpers(unittest.TestCase):
    def test_compact_and_speculate_helpers(self):
        jiti_entry = os.path.join(ROOT, "experiments", "node_modules", "jiti", "lib", "jiti.mjs")
        script = f"""
        import assert from 'node:assert/strict';
        import {{ createJiti }} from {json.dumps(jiti_entry)};
        const jiti = createJiti(import.meta.url);
        const {{ compactText, queryStoredOutput }} = await jiti.import({json.dumps(os.path.join(OPT_DIR, 'opt7-compact-ext.ts'))});
        const {{ isReadOnlyBash, extractPartialReadPath, extractPrefetchCandidates }} = await jiti.import({json.dumps(os.path.join(OPT_DIR, 'speculate_core.ts'))});

        // Verify all extension files load cleanly through pi's jiti loader
        for (const f of [
          'container_client.ts', 'docker_ops.ts', 'async_jobs.ts', 'speculate_core.ts',
          'opt1-codemode-ext.ts', 'opt2-nonblocking-ext.ts', 'opt3-warm-ext.ts',
          'opt4-speculate-ext.ts', 'opt6-protocol-ext.ts', 'opt7-compact-ext.ts',
          'combined-tools-ext.ts',
        ]) {{
          const m = await jiti.import({json.dumps(OPT_DIR)} + '/' + f);
          assert.ok(m, 'failed to load ' + f);
        }}

        const big = Array.from({{length: 100}}, (_, i) => i === 50 ? 'ERROR: boom at line 51' : `line ${{i+1}}`).join('\\n');
        const c = compactText(big, 'out_1', 500, 45);
        assert.equal(c.wasCompacted, true);
        assert.ok(c.compacted.includes('handle=out_1'));
        assert.ok(c.compacted.includes('ERROR: boom at line 51'));
        const q = queryStoredOutput({{ handle: 'out_1', toolName: 'bash', text: big, lines: big.split('\\n') }}, 1, 10, 'boom');
        assert.ok(q.includes('L51: ERROR: boom at line 51'));

        assert.equal(isReadOnlyBash('grep -rn foo src/ | head -n 20'), true);
        assert.equal(isReadOnlyBash('cat a.txt > b.txt'), false);
        assert.equal(isReadOnlyBash('rm -rf /tmp/x'), false);
        assert.equal(isReadOnlyBash('sed -i s/a/b/ file.txt'), false);
        assert.equal(isReadOnlyBash('git status && git diff'), true);
        assert.equal(isReadOnlyBash('git checkout main'), false);

        assert.equal(extractPartialReadPath('{{"path": "/app/foo.py", "off'), '/app/foo.py');
        assert.equal(extractPartialReadPath('{{"path": "/app/fo'), null);

        const cands = extractPrefetchCandidates('src/main.py:12:hello\\n./lib/util.ts:4:x\\n', '/app', 5);
        assert.deepEqual(cands, ['/app/src/main.py', '/app/lib/util.ts']);
        console.log('TS_HELPERS_OK');
        """
        r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("TS_HELPERS_OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
