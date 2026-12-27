// Parse strings only. Do not resolve imports, load tsconfig or execute application code.
const fs = require('node:fs')
// For local tests set REVIEW_TYPESCRIPT to the absolute path of the installed typescript.js.
const ts = require(process.env.REVIEW_TYPESCRIPT)
const [name, before, after] = JSON.parse(fs.readFileSync(0, 'utf8'))

const typography = /^(?:text-(?:xs|sm|base|lg|xl|2xl|3xl|left|right|center)|font-(?:normal|medium|semibold|bold|black))$/
const captions = /^(?:h[1-6]|th|td|div|p|span|label)$/
const containers = /^(?:div|section|article|header|main|thead|tbody|table|tr|th|td|ul|li|label)$/

function staticCaption(node, replace) {
  const tag = node.openingElement.tagName.getText()
  if (!captions.test(tag) || node.children.length !== 1 || !ts.isJsxText(node.children[0])) return
  // Leave buttons, dialogs, alerts, interactive controls and custom components intact.
  for (let parent = node.parent; parent; parent = parent.parent) {
    if (!ts.isJsxElement(parent)) continue
    const opening = parent.openingElement
    if (!containers.test(opening.tagName.getText()) ||
        opening.attributes.properties.some(a => !ts.isJsxAttribute(a) || /^(role|on[A-Z])/.test(a.name.text))) return
  }
  let classes
  for (const attr of node.openingElement.attributes.properties) {
    if (!ts.isJsxAttribute(attr) || !attr.initializer) return
    // Preserve the actual span of an empty-state cell and reject computed values.
    if (tag === 'td' && attr.name.text === 'colSpan' && /^\{\d+\}$/.test(attr.initializer.getText())) continue
    if (classes || attr.name.text !== 'className' || !ts.isStringLiteral(attr.initializer)) return
    classes = attr.initializer
  }
  if (classes) {
    const styles = classes.text.split(/\s+/).filter(c => !typography.test(c))
    if (styles.some(c => /(?:danger|warning)/.test(c))) return
    replace(classes, JSON.stringify(styles.join(' ')))
  }
  // Preserve the actual send-window instructions, even when adjusting their typography.
  const text = node.children[0]
  if (name !== 'SendWindowsInput.tsx' && text.text.trim()) replace(text, 'caption')
}

// Recognize the existing status/time formatters only inside display cells of jobs.map.
// Preserve the full source of the selection and action cells, including every callback.
function formattedRow(file, node, replace) {
  if (!ts.isCallExpression(node) || node.expression.getText() !== 'jobs.map' || node.arguments.length !== 1) return
  const arrow = node.arguments[0]
  if (!ts.isArrowFunction(arrow) || !ts.isBlock(arrow.body)) return
  const statements = arrow.body.statements
  if (statements.length !== 2 || !ts.isReturnStatement(statements[1])) return
  const expr = statements[1].expression
  if (!expr || !ts.isParenthesizedExpression(expr) || !ts.isJsxElement(expr.expression)) return
  const row = expr.expression
  if (row.openingElement.tagName.getText() !== 'tr' ||
      !/^\{\s*const deletedTime = formatActivityTime\(job\.deleted_at\)\s+return \(\s*$/.test(
        file.text.slice(arrow.body.getStart(), row.getStart())) ||
      !/^\s*\)\s*\}$/.test(file.text.slice(row.end, arrow.body.end))) return
  const imports = [
    "import { formatActivityTime } from '@/lib/serverTimestamp'",
    "import { getStatusLabel } from '@/lib/status'",
  ].map(line => file.statements.find(s => ts.isImportDeclaration(s) && s.getText() === line))
  if (imports.some(s => !s || file.text[s.end] !== '\n') || ['getStatusLabel', 'formatActivityTime', 'deletedTime'].some(
    id => file.text.split(id).length !== 3)) return
  let status = false, time = false
  const cells = []
  for (const cell of row.children) {
    if (ts.isJsxText(cell) && !cell.text.trim()) continue
    if (!ts.isJsxElement(cell) || cell.openingElement.tagName.getText() !== 'td') return
    let html = cell.getText()
    if (cell.children.length === 1 && ts.isJsxExpression(cell.children[0])) {
      const contents = cell.children[0].getText()
      if (contents === '{getStatusLabel(job.status)}') {
        html = cell.openingElement.getText() + '{job.status}</td>'
        status = true
      }
      if (contents === "{deletedTime || job.deleted_at || '-'}") {
        const opening = cell.openingElement.getText()
        const title = ' title={job.deleted_at || undefined}>'
        if (!opening.endsWith(title)) return
        html = opening.slice(0, -title.length) + ">{job.deleted_at || '-'}</td>"
        time = true
      }
    }
    cells.push(html)
  }
  if (!status || !time) return
  for (const entry of imports) replace(entry, '', entry.end + 1)
  replace(arrow.body, row.openingElement.getText() + cells.join('') + row.closingElement.getText())
  return true
}

// Only status messages. Preserve conditions, severity, fallback expressions,
// URLs, fields, confirmation prompts, and every state transition.
function hookMessage(node, replace) {
  if (!ts.isCallExpression(node) || node.arguments.length !== 1) return
  const fn = node.expression.getText()
  const arg = node.arguments[0]
  function label(value) {
    if (ts.isStringLiteral(value) && value.text.trim()) replace(value, "'<message>'")
  }
  if (fn === 'setError') {
    if (ts.isConditionalExpression(arg)) {
      label(arg.whenTrue)
      label(arg.whenFalse)
    } else label(arg)
  }
  if (fn === 'setMessage' && ts.isObjectLiteralExpression(arg)) {
    for (const prop of arg.properties) {
      if (!ts.isPropertyAssignment(prop) || prop.name.getText() !== 'text') continue
      const text = prop.initializer
      if (ts.isBinaryExpression(text) && text.operatorToken.kind === ts.SyntaxKind.BarBarToken) label(text.right)
      else label(text)
    }
  }
}

// Keep every proxy handler, the health endpoint and the identity check. Only the
// lifecycle of a local health probe is eligible for a single manual assessment.
function proxyBoundary(source) {
  const file = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS)
  if (file.parseDiagnostics.length) return null
  const probes = file.statements.filter(s => ts.isFunctionDeclaration(s) && s.name?.text === 'existingRuntimeHealthy')
  if (probes.length !== 1 || !probes[0].body) return null
  const body = probes[0].body
  const endpoints = [], checks = []
  let unsafe = false
  function inspect(node) {
    if (ts.isCallExpression(node)) {
      const fn = node.expression.getText()
      const args = node.arguments.map(arg => arg.getText())
      if (fn === 'http.get') endpoints.push(args.slice(0, 2))
      else if (fn === 'resolve' || fn === 'finish') {
        if (args.length !== 1) unsafe = true
        else if (args[0] !== 'false' && !(fn === 'resolve' && args[0] === 'value')) checks.push(args[0])
      } else if (!['response.on', 'request.on', 'request.destroy', 'JSON.parse'].includes(fn)
          && !/^http\.get\([\s\S]*\)\.on$/.test(fn)) unsafe = true
    }
    if (ts.isReturnStatement(node) && node.expression && !ts.isAwaitExpression(node.expression)
        && node.expression.kind !== ts.SyntaxKind.FalseKeyword) unsafe = true
    ts.forEachChild(node, inspect)
  }
  inspect(body)
  if (unsafe || endpoints.length !== 1 || checks.length !== 1) return null
  const outside = source.slice(0, body.getStart(file)) + '{}' + source.slice(body.end)
  const controls = ts.createSourceFile(name, outside, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS)
  return JSON.stringify([ts.createPrinter({ removeComments: true }).printFile(controls), endpoints, checks])
}

function normalize(source) {
  if (name === 'cdp-proxy.mjs') return proxyBoundary(source)
  const hook = name === 'useDashboard.ts' || name === 'useConfig.ts'
  const kind = hook ? ts.ScriptKind.TS : ts.ScriptKind.TSX
  const file = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true, kind)
  if (file.parseDiagnostics.length) return null
  const edits = []
  function replace(node, value, end = node.end) {
    edits.push([node.getStart(file), end, value])
  }
  function visit(node) {
    if (name === 'RecycleBinPanel.tsx' && formattedRow(file, node, replace)) return
    if (hook) hookMessage(node, replace)
    else if (ts.isJsxElement(node)) staticCaption(node, replace)
    ts.forEachChild(node, visit)
  }
  visit(file)
  for (const [start, end, value] of edits.sort((a, b) => b[0] - a[0])) {
    source = source.slice(0, start) + value + source.slice(end)
  }
  // Compare parsed formatting, preserving comments (including TS directives),
  // JSX text, automatic semicolon insertion, values and every expression.
  const normalized = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true, kind)
  if (normalized.parseDiagnostics.length) return null
  return ts.createPrinter().printFile(normalized)
}

// Collect protected actions from parsed code. A log line or label that happens
// to mention a send method must not turn an unrelated change into two votes.
function protectedActions(source) {
  const file = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true,
    name.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  if (file.parseDiagnostics.length) return null
  const actions = []
  const printer = ts.createPrinter({ removeComments: true })
  const record = node => actions.push(printer.printNode(ts.EmitHint.Unspecified, node, file))
  function inspect(node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === 'sendWindowsError') record(node)
    if (ts.isVariableDeclaration(node) && name === 'SendWindowsInput.tsx'
        && ['time', 'windowPattern', 'update'].includes(node.name.getText())) record(node)
    if (ts.isCallExpression(node)) {
      const method = node.expression.getText().split('.').pop()
      if (/^(send\w*|deliver\w*|onPermanentDelete|onRestore|runPreflight|startTask|retryTask|confirmDelivery|uploadResume|saveCredentials)$/.test(method)) record(node)
      if (method === 'fetch') {
        const target = node.arguments[0]
        // Ordinary export filters are fields copied from the filter form. Keep
        // the selection, destination, authorization and computed values intact.
        if (target && ts.isStringLiteral(target) && target.text === '/api/jobs/export') {
          const result = ts.transform(node, [context => {
            function visit(child) {
              if (ts.isObjectLiteralExpression(child)) {
                const owner = ts.isConditionalExpression(child.parent) ? child.parent.parent : child.parent
                if (ts.isPropertyAssignment(owner) && owner.name.getText() === 'filters') {
                  return ts.factory.updateObjectLiteralExpression(child, child.properties.filter(p =>
                    !ts.isPropertyAssignment(p) || !ts.isIdentifier(p.name) ||
                    !ts.isPropertyAccessExpression(p.initializer) || p.initializer.expression.getText() !== 'filters'
                  ))
                }
              }
              return ts.visitEachChild(child, visit, context)
            }
            return visit
          }])
          record(result.transformed[0])
          result.dispose()
        // Local search, scoring previews and draft generation still require manual review.
        } else if (!target || !(
          (ts.isStringLiteral(target) && ['/api/scoring/preview', '/api/workbench/greetings', '/api/jobs/search'].includes(target.text)) ||
          (ts.isTemplateExpression(target) && target.head.text === '/api/jobs/search?')
        )) record(node)
      }
    }
    if (ts.isPropertyAssignment(node) && /^(api_key|auth_token|local_cli_grant|send_windows)$/.test(node.name.text)) record(node)
    ts.forEachChild(node, inspect)
  }
  inspect(file)
  return JSON.stringify(actions)
}

const left = normalize(before)
if (left !== null && left === normalize(after)) console.log(name === 'cdp-proxy.mjs' ? 'review' : 'display')
else if (name === 'cdp-proxy.mjs') console.log('sensitive')
else {
  const oldActions = protectedActions(before)
  const newActions = protectedActions(after)
  if (oldActions === null || newActions === null) console.log('invalid')
  else console.log(oldActions === newActions ? 'review' : 'sensitive')
}
