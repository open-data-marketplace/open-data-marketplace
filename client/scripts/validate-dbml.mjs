import { Parser } from '@dbml/core'
import { readFile } from 'node:fs/promises'
import { readFileSync } from 'node:fs'

// Test-time semantic validation only; FastAPI never shells out to Node.js.
const input = process.argv[2] ? await readFile(process.argv[2], 'utf8') : readFileSync(0, 'utf8')
try {
  const database = Parser.parse(input, 'dbmlv2')
  process.stdout.write(JSON.stringify(database.export()))
} catch (error) {
  console.error(JSON.stringify(error.diags ?? String(error)))
  process.exitCode = 1
}
