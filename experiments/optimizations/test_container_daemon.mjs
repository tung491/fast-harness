// Test ContainerClient against real Docker containers (Python daemon + sh fallback).
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { createJiti } from "../node_modules/jiti/lib/jiti.mjs";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const jiti = createJiti(import.meta.url);
const { ContainerClient } = await jiti.import(path.join(HERE, "container_client.ts"));

async function testImage(image, label) {
  const ctr = `fh-test-${label}-${Date.now()}`;
  const dexecLog = path.join(HERE, `_tmp_dexec_${label}.jsonl`);
  const warmLog = path.join(HERE, `_tmp_warm_${label}.jsonl`);
  fs.rmSync(dexecLog, { force: true });
  fs.rmSync(warmLog, { force: true });

  const r = spawnSync("docker", ["run", "-d", "--name", ctr, "--platform", "linux/amd64", "--entrypoint", "sleep", image, "infinity"], {
    encoding: "utf8",
  });
  assert.equal(r.status, 0, r.stderr);

  try {
    const client = new ContainerClient({
      container: ctr,
      remoteCwd: "/app",
      localCwd: "/tmp",
      persistentBash: true,
      warmCache: true,
      warmIndex: true,
      dexecLogPath: dexecLog,
      warmLogPath: warmLog,
    });
    await client.ensureStarted();
    await client.writeFile("/tmp/fh_probe.txt", "hello_fast_harness_123\n");
    await client.access("/tmp/fh_probe.txt");
    const b1 = await client.readFile("/tmp/fh_probe.txt");
    assert.equal(b1.toString("utf8"), "hello_fast_harness_123\n");
    const b2 = await client.readFile("/tmp/fh_probe.txt");
    assert.equal(b2.toString("utf8"), "hello_fast_harness_123\n");

    let out = "";
    const res1 = await client.execBash("export FH_X=99", "/tmp", { onData: (d) => (out += d.toString()) });
    assert.equal(res1.exitCode, 0);
    out = "";
    const res2 = await client.execBash("echo val=$FH_X", "/tmp", { onData: (d) => (out += d.toString()) });
    assert.equal(res2.exitCode, 0);
    assert.ok(out.includes("val=99"), `persistent env missing: ${out}`);

    const ws = await client.warmSearch("hello_fast_harness_123", "/tmp/fh_probe.txt");
    // warm_search in Python searches indexed /app; in sh fallback searches path directly
    assert.ok(Array.isArray(ws.matches));

    await client.shutdown();

    const nExecs = fs.readFileSync(dexecLog, "utf8").trim().split("\n").filter(Boolean).length;
    assert.equal(nExecs, 1, `expected 1 docker exec, got ${nExecs}`);
    console.log("CONTAINER_DAEMON_OK", { label, image, nExecs });
  } finally {
    spawnSync("docker", ["rm", "-f", ctr]);
    fs.rmSync(dexecLog, { force: true });
    fs.rmSync(warmLog, { force: true });
  }
}

await testImage("alexgshaw/extract-elf:20251031", "py");
await testImage("alexgshaw/sqlite-with-gcov:20251031", "sh");
