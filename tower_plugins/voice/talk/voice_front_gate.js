// 语音前台的命令行只放行自己那一套命令：别的一律拦下，免得绕过「收不回的先问用户」。
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('../../../', import.meta.url)).replace(/\/$/, '')      // 只许进自己的仓库：别处可能放着冒名的同名程序
const OURS = /^python3 -m tower_plugins\.voice\.talk\.voice_dispatch [a-z-]+(?=\s|$)/
const TAIL = /^(?:[ \t]+2>&1|[ \t]+<[ \t]*\/dev\/null|[ \t]*\|[ \t]*(?:head|tail)(?: -(?:n ?|c ?)?\d+)?)*[ \t]*$/
const HERE = /^[ \t]*<<[ \t]*(['"])(\w+)\1(?:[ \t]+2>&1)?[ \t]*\n([\s\S]*)$/

/** 放行返回空，拦下返回原因。引号外不许再接别的命令，引号里、脚本外不许夹带替换。 */
export function refuse(command) {
  const text = String(command || '').trim().replace(/^cd ("?)([^"\n;&|]+?)\/?\1 && /, (all, _, where) => where === ROOT ? '' : all), head = OURS.exec(text)
  if (!head) return '只能跑开场规则里列的命令；清单里没有的事用 improvise 办'
  let rest = text.slice(head[0].length)
  for (;;) {
    const word = /^[ \t]+(?:"((?:[^"\\]|\\[\s\S])*)"|'[^']*'|[^\s"'`$;&|<>(){}*?\\#!~]+)(?=\s|$|[|<])/.exec(rest)
    if (!word) break
    if (word[1] !== undefined && /`|\$[({[]/.test(word[1].replace(/\\[\s\S]/g, ''))) return '内容里不能夹带别的命令'
    rest = rest.slice(word[0].length)
  }
  if (TAIL.test(rest)) return ''
  const here = HERE.exec(rest)
  if (here && /^improvise\b/.test(head[0].split(' ').pop())) {
    const lines = here[3].split('\n'), end = lines.indexOf(here[2])
    if (end >= 0 && !lines.slice(end + 1).join('').trim()) return ''
    if (end < 0) return ''          // 没写收尾那行：到结尾都是脚本
    return '脚本后面不能再接别的命令'
  }
  return '一次只跑一条，后面不能再接别的命令；脚本写成 <<\'END\' 换行、最后单独一行 END'
}

export default function (pi) {
  pi.on('tool_call', (event) => {
    const reason = refuse(event.input && event.input.command)
    if (reason) return { block: true, reason }
  })
}
