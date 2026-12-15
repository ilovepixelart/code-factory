import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { git } from './fixtures'

type Files = Record<string, string>

function nodeProject(script: string, source: string): Files {
  return {
    'package.json': JSON.stringify({
      name: 'sample',
      version: '1.0.0',
      private: true,
      scripts: { test: 'node ' + script, check: 'npm run test' },
    }),
    'package-lock.json': JSON.stringify({
      name: 'sample',
      version: '1.0.0',
      lockfileVersion: 3,
      packages: { '': { name: 'sample', version: '1.0.0' } },
    }),
    [script]: source,
  }
}

function under(directory: string, files: Files): Files {
  return Object.fromEntries(
    Object.entries(files).map(([name, text]) => [directory + '/' + name, text]),
  )
}

const typescript = nodeProject(
  'test.ts',
  `import assert from 'node:assert/strict'
const total = (prices: number[]): number => prices.reduce((sum, item) => sum + item, 0)
assert.equal(total([2, 3]), 5)
`,
)
const python = {
  'pyproject.toml': '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
  'tests/test_math.py': 'def test_total():\n    assert sum([2, 3]) == 5\n',
}
export const projects = {
  javascript: nodeProject('test.js', 'console.log("ok")'),
  preflight: {
    'package.json': JSON.stringify({
      private: true,
      scripts: { test: 'node test.js' },
      devDependencies: { vitest: '4.0.0' },
    }),
    'test.js': 'console.log("ok")',
    '.npmrc': 'registry=https://registry.npmjs.org/\n',
    '.code-factory/config.toml':
      '[checks]\ncontainer = "sample"\ncontainer_engine = "unavailable-playground-engine"\n',
  },
  broken: nodeProject('test.js', 'throw new Error("fixture failure")'),
  python,
  typescript,
  go: {
    'go.mod': 'module example.invalid/sample\n\ngo 1.21\n',
    'total_test.go':
      'package sample\nimport "testing"\nfunc TestTotal(t *testing.T) { if 2+3 != 5 { t.Fatal("total") } }\n',
  },
  rust: {
    'Cargo.toml': '[package]\nname = "sample"\nversion = "0.1.0"\nedition = "2021"\n',
    'src/lib.rs': '#[test]\nfn total() { assert_eq!(2 + 3, 5); }\n',
  },
  mixed: { ...under('api', python), ...under('web', typescript) },
  ambiguous: { ...under('first', typescript), ...under('second', typescript) },
  existing: { ...typescript, '.code-factory/config.toml': '[checks]\nmain = "node test.ts"\n' },
}

export function createProject(root: string, files: Files): string {
  mkdirSync(root, { recursive: true })
  git(root, 'init', '-b', 'main')
  for (const [name, text] of Object.entries(files)) {
    const file = join(root, name)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, text)
  }
  git(root, 'add', '.')
  git(root, 'commit', '-m', 'Initial test')
  return join(root, '.code-factory', 'config.toml')
}
