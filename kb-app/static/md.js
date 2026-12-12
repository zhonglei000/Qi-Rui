/* ops-kb Markdown 渲染器（零依赖 · 浏览器全局 KBMD）
   安全前提：先把原文整体转义，再套结构标签——任何用户输入都不会变成可执行 HTML。 */
(function (global) {
  "use strict";

  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/[&<>"']/g, function (c) { return ESC[c]; });
  }

  /* 只放行 http(s)、mailto、锚点与站内相对路径；其余（含 javascript:）一律丢弃。 */
  function safeUrl(raw) {
    var url = String(raw || "").trim();
    if (/^(?:https?:\/\/|mailto:|#|\/(?!\/)|\.\.?\/)/i.test(url)) { return url; }
    return "";
  }

  /* 图片：本地附件补 /a/ 前缀（路径本身是内容哈希，不做任何编解码）；外链只放行 http(s)；
     其余（javascript: / data: / 协议相对 //）一律返回空串，由调用方降级成纯文本。 */
  function imageUrl(raw) {
    var src = String(raw || "").trim();
    var at = src.indexOf("99-attachments/");
    if (at >= 0) { return "/a/" + src.slice(at); }
    if (/^https?:\/\//i.test(src)) { return src; }
    if (/^\/(?!\/)/.test(src) || /^\.\.?\//.test(src)) { return src; }
    return "";
  }

  function inline(text) {
    var s = escapeHtml(text).replace(/\u0001/g, "#")
      .replace(/\\([\x60*_{}()#+.!>|-])/g, "$1");
    var held = [];
    function hold(value) {
      held.push(value);
      return "\u0001" + (held.length - 1) + "\u0001";
    }
    // Protect generated code spans from later emphasis/highlight substitutions.
    s = s.replace(/\x60([^\x60]+)\x60/g, function (m, code) { return hold("<code>" + code + "</code>"); });
    s = s.replace(/\*\*([^*]+)\*\*/g, function (m, bold) { return "<strong>" + bold + "</strong>"; });
    s = s.replace(/(^|[^*\w])\*([^*]+)\*/g, function (m, pre, em) { return pre + "<em>" + em + "</em>"; });
    /* 图片必须先于链接处理；alt / src / title 在上面的 escapeHtml 里已整体转义过，
       这里直接落进属性就是安全的（引号已变成 &quot;）。 */
    /* src 允许括号（平衡匹配）；title 在这里已被 escapeHtml 成 &quot;...&quot;，所以按转义后的形态匹配。 */
    s = s.replace(/!\[([^\]]*)\]\(((?:[^()\s]|\([^()]*\))*)(?:\s+&quot;(.*?)&quot;)?\)/g, function (m, alt, raw, title) {
      var src = imageUrl(raw);
      if (!src) { return "〔图片〕" + (alt ? "（" + alt + "）" : ""); }
      /* 不用 loading="lazy"：高度未定的图片会被 Chromium 判成"不在视口"而无限期不加载。
         alt 为空时用文件名兜底，便于无障碍与失败时辨识。 */
      var name = (src.split("?")[0].split("/").pop() || "图片");
      var attrs = ' src="' + src + '" alt="' + (alt || name) + '"' +
        ' loading="eager" decoding="async" style="max-width:100%;height:auto"';
      if (title) { attrs += ' title="' + title + '"'; }
      if (/^https?:\/\//i.test(src)) { attrs += ' referrerpolicy="no-referrer"'; }
      return "<img" + attrs + ">";
    });
    s = s.replace(/\[([^\]]*)\]\(((?:[^()\s]|\([^()]*\))+)\)/g, function (m, label, raw) {
      var href = safeUrl(raw);
      if (!href) { return label; }
      return '<a href="' + href + '" target="_blank" rel="noopener noreferrer">' + (label || href) + "</a>";
    });
    // Keep generated links/tags/attributes opaque; apply ==highlight== only to other text nodes.
    s = s.replace(/<a\b[^>]*>[\s\S]*?<\/a>/g, hold);
    s = s.replace(/<[^>]+>/g, hold);
    s = s.replace(/(^|[^=])==([^=\n\u0001]+)==(?![=])/g, function (m, before, value) {
      return before + '<mark class="md-highlight">' + value + "</mark>";
    });
    function restore(value) {
      return value.replace(/\u0001(\d+)\u0001/g, function (m, index) {
        return restore(held[Number(index)] || "");
      });
    }
    s = restore(s);
    return s;
  }

  /* GFM 表格：`| a | b |` + `| --- | :---: |` + 数据行；\| 视为单元格里的字面竖线。 */
  function splitRow(line) {
    var s = String(line || "").trim();
    if (s.charAt(0) === "|") { s = s.slice(1); }
    if (s.charAt(s.length - 1) === "|" && s.charAt(s.length - 2) !== "\\") { s = s.slice(0, -1); }
    var cells = [];
    var cur = "";
    for (var k = 0; k < s.length; k += 1) {
      var ch = s.charAt(k);
      if (ch === "\\" && s.charAt(k + 1) === "|") { cur += "\\|"; k += 1; continue; }
      if (ch === "|") { cells.push(cur); cur = ""; continue; }
      cur += ch;
    }
    cells.push(cur);
    return cells.map(function (c) { return c.replace(/\\\|/g, "|").trim(); });
  }

  function isSep(line) {
    if (String(line || "").indexOf("|") < 0) { return false; }
    var cells = splitRow(line);
    if (!cells.length) { return false; }
    return cells.every(function (c) { return /^:?-{1,}:?$/.test(c); });
  }

  function isTableStart(lines, idx) {
    return idx + 1 < lines.length && String(lines[idx]).indexOf("|") >= 0 && isSep(lines[idx + 1]);
  }

  /* 窄屏表格要按卡片堆叠，每个 td 靠 data-label 带上自己的表头 */
  function plainCell(text) {
    return String(text || "")
      .replace(/\x60([^\x60]*)\x60/g, "$1")
      .replace(/\*\*([^*]*)\*\*/g, "$1")
      .replace(/__([^_]*)__/g, "$1")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/<[^>]+>/g, "")
      .replace(/[*_~]/g, "")
      .trim()
      .slice(0, 24);
  }

  function cellTag(tag, text, align, label) {
    var style = align ? ' style="text-align:' + align + '"' : "";
    var lab = label ? ' data-label="' + escapeHtml(label) + '"' : "";
    return "<" + tag + style + lab + ">" + inline(text || "") + "</" + tag + ">";
  }

  /* 围栏语言标识白名单：用于识别"语言被当成内容首行"的坏数据 */
  var LANGS = /^(bash|sh|shell|zsh|ini|conf|yaml|yml|json|json5|java|js|javascript|ts|typescript|py|python|go|ruby|rb|sql|promql|prometheus|css|scss|html|xml|makefile|dockerfile|groovy|kotlin|scala|powershell|ps1|cs|csharp|diff|log|text|plaintext|toml|nginx|properties|systemd)$/i;

  /* ---------- 语法高亮（自研零依赖） ----------
     只对【已转义】的文本插 <span class="tk-*">，不增删任何字符；
     不认识的语言直接原样返回，保证 textContent 与原文逐字符一致。 */
  var STR_DQ = "&quot;(?:[^&]|&(?!quot;))*&quot;";
  var STR_SQ = "&#39;(?:[^&]|&(?!#39;))*&#39;";

  var HL = {
    bash: {
      re: /(#[^\n]*)|(&quot;(?:[^&]|&(?!quot;))*&quot;|&#39;(?:[^&]|&(?!#39;))*&#39;)|(\$\{?[A-Za-z_][A-Za-z0-9_]*\}?)|(\b(?:if|then|else|elif|fi|for|while|until|do|done|case|esac|in|function|return|exit|local|export|readonly|set|shift|source|echo|printf|cd|sudo|grep|awk|sed|cat|tail|head|mkdir|rm|chmod|chown|systemctl|docker|kubectl|curl|jq)\b)|(-{1,2}[A-Za-z][\w-]*)|(\b\d+(?:\.\d+)?\b)/g,
      cls: ["com", "str", "fn", "kw", "op", "num"]
    },
    yaml: {
      re: /(#[^\n]*)|(^[ \t-]*[A-Za-z_][\w.-]*(?=[ \t]*:))|(&quot;(?:[^&]|&(?!quot;))*&quot;|&#39;(?:[^&]|&(?!#39;))*&#39;)|(\b(?:true|false|null|yes|no|on|off)\b)|(\b\d+(?:\.\d+)?\b)/gm,
      cls: ["com", "fn", "str", "kw", "num"]
    },
    json: {
      re: /(&quot;(?:[^&]|&(?!quot;))*&quot;)|(\b(?:true|false|null)\b)|(-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g,
      cls: ["str", "kw", "num"]
    },
    ini: {
      re: /([#;][^\n]*)|(^\[[^\]\n]*\])|(^[ \t]*[A-Za-z_][\w.-]*(?=[ \t]*=))|(&quot;(?:[^&]|&(?!quot;))*&quot;|&#39;(?:[^&]|&(?!#39;))*&#39;)|(\b\d+\b)/gm,
      cls: ["com", "fn", "fn", "str", "num"]
    },
    java: {
      re: /(\/\/[^\n]*|\/\*[\s\S]*?\*\/)|(&quot;(?:[^&]|&(?!quot;))*&quot;|&#39;(?:[^&]|&(?!#39;))*&#39;)|(@[A-Za-z_]\w*)|(\b(?:public|private|protected|class|interface|enum|record|static|final|void|new|return|if|else|for|while|try|catch|finally|throw|throws|import|package|extends|implements|this|super|null|true|false|int|long|double|float|boolean|char|byte|short|String|var)\b)|(\b\d+(?:\.\d+)?[LlFfDd]?\b)/g,
      cls: ["com", "str", "fn", "kw", "num"]
    },
    sql: {
      re: /(--[^\n]*|\/\*[\s\S]*?\*\/)|(&#39;(?:[^&]|&(?!#39;))*&#39;)|(\b(?:select|from|where|and|or|not|null|insert|into|values|update|set|delete|create|table|index|view|join|left|right|inner|outer|on|group|by|order|having|limit|offset|as|distinct|union|all|case|when|then|else|end|count|sum|avg|min|max|begin|commit|rollback)\b)/gi,
      cls: ["com", "str", "kw"]
    },
    promql: {
      re: /(#[^\n]*)|(&quot;(?:[^&]|&(?!quot;))*&quot;|&#39;(?:[^&]|&(?!#39;))*&#39;)|(\b(?:rate|irate|increase|delta|idelta|sum|avg|min|max|count|count_values|histogram_quantile|quantile|topk|bottomk|abs|ceil|floor|round|deriv|predict_linear|absent|absent_over_time|clamp_max|clamp_min|label_replace|label_join|vector|scalar|timestamp|sort|sort_desc|stddev|stdvar|avg_over_time|max_over_time|min_over_time|sum_over_time|count_over_time|changes|resets)\b(?=\s*\())|(\b(?:by|without|on|ignoring|group_left|group_right|offset|bool)\b)|(\b\d+(?:\.\d+)?(?:ms|s|m|h|d|w|y)?\b)|([=!~]=?)/g,
      cls: ["com", "str", "fn", "kw", "num", "op"]
    }
  };

  var LANG_ALIAS = {
    bash: "bash", sh: "bash", shell: "bash", zsh: "bash", console: "bash",
    yaml: "yaml", yml: "yaml",
    json: "json", json5: "json", jsonc: "json",
    ini: "ini", conf: "ini", config: "ini", properties: "ini", systemd: "ini", toml: "ini",
    java: "java", kotlin: "java", groovy: "java", scala: "java",
    sql: "sql", mysql: "sql", postgres: "sql", psql: "sql", sqlite: "sql",
    promql: "promql", prometheus: "promql", prom: "promql"
  };

  function langKey(lang) {
    return LANG_ALIAS[String(lang || "").toLowerCase()] || "";
  }

  /* YAML / INI 单独走「行首 key 着色」规则：合并正则漏值，也会把 v1 误判成数字 */
  var KEYVAL_LANGS = { yaml: "yaml", yml: "yaml", ini: "ini", conf: "ini", properties: "ini", toml: "ini", systemd: "ini" };

  function span(cls, text) {
    return text ? '<span class="tk-' + cls + '">' + text + "</span>" : "";
  }

  function highlightKeyVal(escaped, kind) {
    var lines = escaped.split("\n");
    for (var i = 0; i < lines.length; i += 1) {
      var line = lines[i];
      if (/^\s*(#|;)/.test(line)) { lines[i] = span("com", line); continue; }
      var sec = /^(\s*)(\[[^\]]*\])([\s\S]*)$/.exec(line);
      if (kind === "ini" && sec) { lines[i] = sec[1] + span("key", sec[2]) + sec[3]; continue; }
      var kv = /^(\s*(?:-\s+)?)([A-Za-z_][\w.\-]*)(\s*[:=])([\s\S]*)$/.exec(line);
      if (!kv) {
        var dash = /^(\s*)(-\s+)([\s\S]*)$/.exec(line);
        if (dash) { lines[i] = dash[1] + span("op", dash[2]) + dash[3]; }
        continue;
      }
      var head = kv[1] + span("key", kv[2]) + span("op", kv[3]);
      var rest = kv[4];
      if (!/\S/.test(rest)) { lines[i] = head + rest; continue; }
      var quoted = /^(\s*)(&quot;[\s\S]*?&quot;|&#39;[\s\S]*?&#39;)([\s\S]*)$/.exec(rest);
      if (quoted) { lines[i] = head + quoted[1] + span("str", quoted[2]) + quoted[3]; continue; }
      var literal = /^(\s*)(true|false|null|yes|no|on|off)(\s*)$/.exec(rest);
      if (literal) { lines[i] = head + literal[1] + span("kw", literal[2]) + literal[3]; continue; }
      var num = /^(\s*)(-?\d+(?:\.\d+)?)(\s*)$/.exec(rest);
      if (num) { lines[i] = head + num[1] + span("num", num[2]) + num[3]; continue; }
      lines[i] = head + span("str", rest);
    }
    return lines.join("\n");
  }

  function highlight(escaped, lang) {
    var key = langKey(lang);
    if (KEYVAL_LANGS[key]) { return highlightKeyVal(escaped, KEYVAL_LANGS[key]); }
    var spec = key ? HL[key] : null;
    if (!spec) { return escaped; }
    var re = spec.re;
    re.lastIndex = 0;
    var out = "", last = 0, m, guard = 0;
    while ((m = re.exec(escaped)) !== null) {
      guard += 1;
      if (guard > 20000) { break; }
      var picked = -1;
      for (var g = 1; g < m.length; g += 1) { if (m[g] !== undefined) { picked = g; break; } }
      if (picked < 0) { continue; }
      if (m.index > last) { out += escaped.slice(last, m.index); }
      out += '<span class="tk-' + spec.cls[picked - 1] + '">' + m[picked] + "</span>";
      last = m.index + m[0].length;
      if (re.lastIndex === m.index) { re.lastIndex += 1; }
    }
    return out + escaped.slice(last);
  }

  /* 历史笔记里有一批表格被误包进了围栏：渲染时识别出来，按表格渲染 */
  function asTableRows(raw) {
    var rows = String(raw).split("\n").map(function (l) { return l.trim(); }).filter(Boolean);
    if (rows.length < 2) { return null; }
    var pipe = rows.filter(function (l) { return /^\|.*\|$/.test(l); });
    if (pipe.length < rows.length * 0.8) { return null; }
    var sep = rows.filter(function (l) { return /^\|[\s:|-]+\|$/.test(l) && /-/.test(l); });
    if (!sep.length) { return null; }
    return rows;
  }

  function tableFromRows(rows) {
    function cells(line) {
      return line.replace(/^\|/, "").replace(/\|$/, "").split("\|").map(function (c) { return c.trim(); });
    }
    var head = cells(rows[0]);
    var bodyRows = rows.slice(1).filter(function (l) { return !/^\|[\s:|-]+\|$/.test(l); });
    var html = '<div class="table-wrap"><table><thead><tr>';
    var labels = head.map(plainCell);
    head.forEach(function (c) { html += "<th>" + inline(c) + "</th>"; });
    html += "</tr></thead><tbody>";
    bodyRows.forEach(function (l) {
      html += "<tr>";
      cells(l).forEach(function (c, idx) {
        html += "<td" + (labels[idx] ? ' data-label="' + escapeHtml(labels[idx]) + '"' : "") + ">" + inline(c) + "</td>";
      });
      html += "</tr>";
    });
    return html + "</tbody></table></div>";
  }

  /* ---------- 围栏语言自动识别 ----------
     库里的围栏标注不可信：实测 1499 个围栏里有 190 个表格被标成 bash、
     有些 SQL 围栏里放的是 YAML、234 个围栏根本没有标注。
     规则：结构证据强（score >= 5）时以内容为准，否则尊重标注；
     标注缺失或标注是我们不认识的语言，一律交给内容判断。 */
  var DET_RE = {
    sql: /\b(?:select\s|insert\s+into|update\s+\w+\s+set|delete\s+from|create\s+(?:table|index|view|user|tenant|database)|alter\s+table|drop\s+table|show\s+\w+|group\s+by|order\s+by|left\s+join|inner\s+join|union\s+all)\b/gi,
    cmd: /(?:^|\n)[ \t]*(?:sudo|systemctl|docker|kubectl|cat|grep|awk|sed|ls|cd|echo|rm|mkdir|chmod|chown|tar|ssh|scp|curl|wget|yum|dnf|rpm|ip|ss|ping|python3?|mysql|obclient|obd|ps|df|du|mount|umount|sysctl|modprobe|export|source|journalctl|tail|head|lsblk|mkfs|firewall-cmd|subscription-manager|nproc|lscpu|free|swapon|timedatectl|getenforce|useradd|lsblk|tee|xargs|find)\b/gi,
    shellish: /\|\||&&|\$\(|2>&1|<<\s*'?(?:EOF|EOS|EOT)\b|>\s*\/(?:etc|var|tmp|opt|dev)|\bfor\s+\w+\s+in\b|\bdone\b/g,
    yamlKey: /^[ \t]*-?[ \t]*[A-Za-z_][\w.\/-]*:[ \t]/gm,
    iniKey: /^[ \t]*[A-Za-z_][\w.-]*[ \t]*=/gm,
    iniSect: /^[ \t]*\[[^\]\n]+\][ \t]*$/gm,
    promFn: /\b(?:rate|irate|increase|histogram_quantile|sum|avg|count|min|max|topk|absent|delta)\s*\(/g,
    promRange: /\[\s*\d+(?:ms|s|m|h|d|w)\s*\]/g,
    promSel: /\{[^}\n]*\w+\s*(?:=~|!~|!=|=)/g
  };

  function detCount(re, text) {
    var m = String(text || "").match(re);
    return m ? m.length : 0;
  }

  function detectLang(raw) {
    var text = String(raw === null || raw === undefined ? "" : raw);
    var lines = text.split("\n").filter(function (l) { return l.trim(); });
    if (!lines.length) { return { lang: "", score: 0 }; }
    var pipe = 0;
    var sep = 0;
    for (var i = 0; i < lines.length; i += 1) {
      var l = lines[i].trim();
      if (l.charAt(0) === "|") { pipe += 1; }
      if (/^\|?[\s:|-]*-{3,}[\s:|-]*\|?$/.test(l)) { sep += 1; }
    }
    if (sep >= 1 && pipe / lines.length >= 0.5) { return { lang: "table", score: 9 }; }
    var yaml = detCount(DET_RE.yamlKey, text);
    var ini = detCount(DET_RE.iniKey, text);
    var sect = detCount(DET_RE.iniSect, text);
    var sql = detCount(DET_RE.sql, text);
    var cmd = detCount(DET_RE.cmd, text);
    var sh = detCount(DET_RE.shellish, text);
    var s = {};
    if (yaml >= 3 && yaml > ini && cmd === 0) { s.yaml = Math.min(6, yaml + 2); }
    if (ini >= 3 && ini > yaml) { s.ini = Math.min(6, ini + 2); }
    if (sect >= 1 && sect + ini >= 3) { s.ini = Math.max(s.ini || 0, 5); }
    if (sql >= 2) { s.sql = Math.min(7, sql + 2); }
    if (cmd >= 1) { s.sql = Math.min(s.sql || 0, 3); }
    var pfn = detCount(DET_RE.promFn, text);
    var promMark = detCount(DET_RE.promRange, text) + detCount(DET_RE.promSel, text) + detCount(/\)\s*by\s*\(/g, text);
    if (cmd === 0 && (pfn >= 2 || (pfn >= 1 && promMark >= 1))) { s.promql = Math.min(7, pfn + 3); }
    if (cmd >= 1 || sh >= 2) { s.bash = Math.min(7, cmd + (sh ? 2 : 0) + (cmd >= 2 ? 2 : 0)); }
    if (/^\s*[\[{][\s\S]*[\]}]\s*$/.test(text.trim()) && text.indexOf(String.fromCharCode(34)) >= 0) { s.json = 5; }
    if (/\b(?:public|private|protected)\s+\w|\bclass\s+\w+\s*\{|\bimport\s+java\./.test(text)) { s.java = 5; }
    var best = "";
    var hi = 0;
    for (var k in s) {
      if (Object.prototype.hasOwnProperty.call(s, k) && s[k] > hi) { hi = s[k]; best = k; }
    }
    return { lang: best, score: hi };
  }

  function codeBlock(lang, raw) {
    var det = detectLang(raw);
    var declared = String(lang || "").replace(/^\s+|\s+$/g, "").toLowerCase().split(/\s+/)[0];
    if (det.lang === "table") {
      var tbl = asTableRows(raw);
      if (tbl) { return tableFromRows(tbl); }
    }
    if (!declared || declared === "text" || declared === "plain" || declared === "plaintext" || declared === "txt") {
      var tbl2 = asTableRows(raw);
      if (tbl2) { return tableFromRows(tbl2); }
    }
    var known = !!(HL[declared] || KEYVAL_LANGS[declared]);
    var eff = declared;
    if (!declared || !known) { eff = det.lang || ""; }
    else if (det.lang && det.lang !== declared && det.score >= 5) { eff = det.lang; }
    var src = String(raw === null || raw === undefined ? "" : raw).replace(/\r\n?/g, "\n");
    if (src.charAt(src.length - 1) === "\n") { src = src.slice(0, -1); }
    var rows = src.split("\n").map(function (line, idx) {
      return '<span class="cl"><span class="ln" aria-hidden="true">' + (idx + 1) + "</span>" +
        '<span class="ct">' + highlight(escapeHtml(line), eff) + "</span></span>";
    }).join("");
    var cls = eff ? ' class="language-' + escapeHtml(eff) + '"' : "";
    var badge = eff ? '<span class="code-lang">' + escapeHtml(eff) + "</span>" : "";
    return '<div class="code-wrap"><div class="code-bar">' + badge +
      '<button type="button" class="code-copy">复制</button></div>' +
      "<pre><code" + cls + ">" + rows + "</code></pre></div>";
  }

  /* ================= md-v2：行分类器 → 块级状态机 → 渲染 ================= */

  var FENCE_RE = /^ {0,3}(\x60{3,}|~{3,})[ \t]*(.*)$/;
  var FENCE_END = /^ {0,3}(\x60{3,}|~{3,})[ \t]*$/;
  var ATX_RE = /^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$/;
  var HR_RE = /^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$/;
  var QUOTE_RE = /^ {0,3}>[ ]?(.*)$/;
  var UL_RE = /^(\s*)([-*+])\s+(.*)$/;
  var OL_RE = /^(\s*)(\d{1,9})([.)])\s+(.*)$/;
  var BLANK_RE = /^\s*$/;

  /* ① 行分类器：纯函数，只认 markdown 语法，不含题材词表 */
  function classify(line) {
    var t = line === null || line === undefined ? "" : String(line);
    if (BLANK_RE.test(t)) { return { kind: "blank" }; }
    var m = FENCE_RE.exec(t);
    if (m) { return { kind: "fence-open", char: m[1].charAt(0), len: m[1].length, info: (m[2] || "").trim() }; }
    m = ATX_RE.exec(t);
    if (m) { return { kind: "atx", level: m[1].length, text: m[2] }; }
    if (HR_RE.test(t)) { return { kind: "hr" }; }
    m = QUOTE_RE.exec(t);
    if (m) { return { kind: "quote", text: m[1] }; }
    m = UL_RE.exec(t);
    if (m) { return { kind: "list", ordered: false, indent: m[1].length, content: m[3] }; }
    m = OL_RE.exec(t);
    if (m) { return { kind: "list", ordered: true, indent: m[1].length, num: Number(m[2]), content: m[4] }; }
    if (t.indexOf("|") >= 0) { return { kind: "table-row", text: t }; }
    return { kind: "text", text: t };
  }

  function indentOf(line) { var m = /^\s*/.exec(String(line)); return m ? m[0].length : 0; }

  function fenceEnd(line, char, len) {
    var m = FENCE_END.exec(line);
    return !!(m && m[1].charAt(0) === char && m[1].length >= len);
  }

  function isTableSep(line) {
    if (String(line || "").indexOf("|") < 0) { return false; }
    var cells = splitRow(line);
    if (!cells.length) { return false; }
    return cells.every(function (c) { return /^:?-{1,}:?$/.test(c); });
  }
  function isTableStart(lines, idx) {
    return idx + 1 < lines.length && String(lines[idx]).indexOf("|") >= 0 && isTableSep(lines[idx + 1]);
  }
  function isSetextUnderline(line) {
    return /^ {0,3}(=+|-+)[ \t]*$/.test(String(line || ""));
  }

  /* ② 块级状态机 */
  function parse(src) {
    var lines = String(src === null || src === undefined ? "" : src).replace(/\r\n?/g, "\n").split("\n");
    var blocks = [];
    var i = 0;
    while (i < lines.length) {
      var tok = classify(lines[i]);
      if (tok.kind === "blank") { i += 1; continue; }

      if (tok.kind === "fence-open") {
        var body = [];
        var j = i + 1;
        while (j < lines.length && !fenceEnd(lines[j], tok.char, tok.len)) { body.push(lines[j]); j += 1; }
        blocks.push({ type: "code", lang: (tok.info || "").split(/\s+/)[0] || "", text: body.join("\n") });
        i = Math.min(lines.length, j + 1);
        continue;
      }
      if (tok.kind === "atx") { blocks.push({ type: "heading", level: tok.level, text: tok.text }); i += 1; continue; }
      if (tok.kind === "hr") { blocks.push({ type: "hr" }); i += 1; continue; }
      if (tok.kind === "quote") {
        var q = [];
        while (i < lines.length) {
          var qt = classify(lines[i]);
          if (qt.kind === "quote") { q.push(qt.text); i += 1; continue; }
          if (qt.kind === "blank") { break; }
          if (q.length) { q.push(lines[i]); i += 1; continue; }
          break;
        }
        blocks.push({ type: "quote", blocks: parse(q.join("\n")) });
        continue;
      }
      if (tok.kind === "list") { i = parseList(lines, i, blocks); continue; }
      if (isTableStart(lines, i)) { i = parseTable(lines, i, blocks); continue; }
      if (isSetextUnderline(lines[i + 1]) && tok.kind === "text") {
        blocks.push({ type: "heading", level: /=/.test(lines[i + 1]) ? 1 : 2, text: tok.text.trim() });
        i += 2;
        continue;
      }
      i = parseParagraph(lines, i, blocks);
    }
    return blocks;
  }

  /* 列表：空行不断表、缩进续行、嵌套、序号自增 */
  function parseList(lines, i, blocks) {
    var first = classify(lines[i]);
    var ordered = first.ordered;
    var baseIndent = first.indent;
    var items = [];
    var j = i;
    while (j < lines.length) {
      var t = classify(lines[j]);
      if (t.kind === "blank") {
        var k = j + 1;
        while (k < lines.length && classify(lines[k]).kind === "blank") { k += 1; }
        if (k < lines.length) {
          var nt = classify(lines[k]);
          if (nt.kind === "list" && nt.ordered === ordered && nt.indent <= baseIndent + 1) { j = k; continue; }
          if (indentOf(lines[k]) >= baseIndent + 2 && nt.kind !== "list") { j = k; continue; }
        }
        break;
      }
      if (t.kind !== "list" || t.ordered !== ordered || t.indent > baseIndent + 1) { break; }
      var prevNum = items.length ? items[items.length - 1].num : 0;
      var num = ordered ? (t.num || prevNum + 1) : null;
      var markerLen = ordered ? (String(num).length + 2) : 2;
      var contentIndent = t.indent + markerLen;
      var bodyLines = [t.content];
      j += 1;
      while (j < lines.length) {
        var ct = classify(lines[j]);
        if (ct.kind === "blank") {
          var kk = j + 1;
          while (kk < lines.length && classify(lines[kk]).kind === "blank") { kk += 1; }
          if (kk < lines.length) {
            var after = classify(lines[kk]);
            var ind0 = indentOf(lines[kk]);
            if (after.kind === "list" && after.ordered === ordered && after.indent <= baseIndent + 1) { break; }
            if (ind0 >= contentIndent) { j = kk; continue; }
          }
          break;
        }
        var ind = indentOf(lines[j]);
        if (ind >= contentIndent) { bodyLines.push(lines[j].slice(contentIndent)); j += 1; continue; }
        if ((ct.kind === "text" || ct.kind === "table-row") && ind <= baseIndent + 1) { bodyLines.push(lines[j].trim()); j += 1; continue; }
        break;
      }
      items.push({ num: num, lines: bodyLines });
    }
    blocks.push({ type: "list", ordered: ordered, start: ordered && items.length ? items[0].num : 1, items: items });
    return j;
  }

  function parseTable(lines, i, blocks) {
    var head = splitRow(lines[i]);
    var aligns = splitRow(lines[i + 1]).map(function (c) {
      var left = c.charAt(0) === ":", right = c.charAt(c.length - 1) === ":";
      if (left && right) { return "center"; }
      if (right) { return "right"; }
      if (left) { return "left"; }
      return "";
    });
    var rows = [];
    var j = i + 2;
    while (j < lines.length) {
      var t = classify(lines[j]);
      if (t.kind === "blank" || t.kind !== "table-row") { break; }
      rows.push(splitRow(lines[j]));
      j += 1;
    }
    blocks.push({ type: "table", head: head, aligns: aligns, rows: rows });
    return j;
  }

  function parseParagraph(lines, i, blocks) {
    var buf = [lines[i]];
    var j = i + 1;
    while (j < lines.length) {
      var t = classify(lines[j]);
      if (t.kind === "blank") { break; }
      if (t.kind === "fence-open" || t.kind === "atx" || t.kind === "hr" || t.kind === "quote" || t.kind === "list") { break; }
      if (isTableStart(lines, j) || isSetextUnderline(lines[j])) { break; }
      buf.push(lines[j]);
      j += 1;
    }
    blocks.push({ type: "para", text: buf.join("\n") });
    return j;
  }

  /* ③ 渲染器 */
  function renderBlocks(blocks, tight) {
    return blocks.map(function (b) { return renderBlock(b, tight); }).join("\n");
  }
  function renderBlock(b, tight) {
    if (b.type === "heading") { return "<h" + b.level + ">" + inline(b.text) + "</h" + b.level + ">"; }
    if (b.type === "hr") { return "<hr>"; }
    if (b.type === "code") { return codeBlock(b.lang, b.text); }
    if (b.type === "quote") { return "<blockquote>" + renderBlocks(b.blocks) + "</blockquote>"; }
    if (b.type === "para") {
      var html = inline(b.text).replace(/\n/g, "<br>");
      return tight ? html : "<p>" + html + "</p>";
    }
    if (b.type === "list") {
      var tag = b.ordered ? "ol" : "ul";
      var attrs = b.ordered && b.start && b.start !== 1 ? ' start="' + b.start + '"' : "";
      var items = b.items.map(function (it) {
        var inner = parse(it.lines.join("\n"));
        var onlyPara = inner.length === 1 && inner[0].type === "para";
        return "<li>" + renderBlocks(inner, onlyPara) + "</li>";
      }).join("");
      return "<" + tag + attrs + ">" + items + "</" + tag + ">";
    }
    if (b.type === "table") {
      var tbl = ['<div class="table-wrap"><table><thead><tr>'];
      var labels = b.head.map(plainCell);
      b.head.forEach(function (cell, idx) { tbl.push(cellTag("th", cell, b.aligns[idx])); });
      tbl.push("</tr></thead><tbody>");
      b.rows.forEach(function (row) {
        tbl.push("<tr>");
        b.head.forEach(function (ignore, idx) { tbl.push(cellTag("td", row[idx] || "", b.aligns[idx], labels[idx])); });
        tbl.push("</tr>");
      });
      tbl.push("</tbody></table></div>");
      return tbl.join("");
    }
    return "";
  }

  function render(src) {
    return renderBlocks(parse(src));
  }

  global.KBMD = {
    render: render,
    parse: parse,
    classify: classify,
    escapeHtml: escapeHtml,
    highlight: highlight
  };
})(window);
