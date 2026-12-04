import { expect, test } from "bun:test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const frontend = path.resolve(import.meta.dir, "..");

function checkUnused(directory: string, ...args: string[]) {
  return Bun.spawnSync([process.execPath, "run", "check:unused", "--directory", directory, ...args], {
    cwd: frontend,
    env: { ...process.env, NO_COLOR: "1" },
    stdout: "pipe",
    stderr: "pipe",
  });
}

test("unused check reports production files and exports without changing source or hiding config errors", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "cashus-knip-"));
  const fixture = {
    "package.json": JSON.stringify({ name: "unused-check-fixture", private: true, type: "module" }),
    "knip.json": fs.readFileSync(path.join(frontend, "knip.json"), "utf8"),
    "src/main.tsx": 'import { used } from "./shared";\nconsole.log(used);\nvoid import("./Lazy").then(({ Lazy }) => Lazy());\n',
    "src/shared.ts": 'export const used = 1;\nexport const unusedExport = 2;\n',
    "src/Lazy.tsx": 'export function Lazy() { return null; }\n',
    "src/Unused.tsx": 'export function Unused() { return null; }\n',
    "src/main.test.ts": 'import { Unused } from "./Unused";\nUnused();\n',
    "src/other.test.tsx": 'export const testOnly = 1;\n',
    "src/other.spec.ts": 'export const specOnly = 1;\n',
    "src/other.spec.tsx": 'export const specComponent = 1;\n',
    "bad.json": '{ "entry": 42 }',
  };
  try {
    for (const [file, source] of Object.entries(fixture)) {
      const target = path.join(directory, file);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, source);
    }
    const before = fs.readdirSync(directory, { recursive: true }).sort();
    const result = checkUnused(directory, "--reporter", "json");
    expect(result.stderr.toString()).not.toContain("ERROR");
    expect(result.exitCode).toBe(0);
    const report = JSON.parse(result.stdout.toString());
    expect(report.issues).toEqual([
      expect.objectContaining({ file: "src/Unused.tsx", files: [expect.anything()] }),
      expect.objectContaining({
        file: "src/shared.ts",
        exports: [expect.objectContaining({ name: "unusedExport" })],
      }),
    ]);
    expect(result.stdout.toString()).not.toMatch(/\.(test|spec)\./);
    expect(result.stdout.toString()).not.toContain("Lazy.tsx");

    const badConfig = checkUnused(directory, "--config", "bad.json");
    expect(badConfig.exitCode).toBe(2);
    expect(badConfig.stderr.toString()).toContain("Invalid input");

    expect(fs.readdirSync(directory, { recursive: true }).sort()).toEqual(before);
    for (const [file, source] of Object.entries(fixture)) {
      expect(fs.readFileSync(path.join(directory, file), "utf8")).toBe(source);
    }
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
}, 20_000);
