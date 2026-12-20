'use strict';

function append(parent, tag, text) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  parent.append(node);
  return node;
}

function entry(list, name, status, matched) {
  const details = append(document.getElementById(list), 'details');
  const title = append(details, 'summary');
  const score = append(title, 'span', status);
  if (matched) score.className = 'hit';
  title.append(name);
  return details;
}

async function read(name) {
  const response = await fetch(name + '.json');
  if (!response.ok) throw new Error(name);
  return response.json();
}

async function report() {
  const [requests, {pin, suites}] = await Promise.all([read('catalogue'), read('queries')]);
  for (const {name, sql, params, matched, work} of requests) {
    const item = entry('catalogue', name, matched ? 'Match' : 'Refused', matched);
    if (matched) {
      const amount = (n, unit) => n.toLocaleString('en-US') + ' ' + unit + (n === 1 ? '' : 's');
      append(item, 'p', amount(work.rows, 'row') + ' returned · ' + amount(work.pages, 'page') +
        ' visited · ' + amount(work.decoded, 'record') + ' decoded');
    }
    append(item, 'pre', sql + '\n\n' + JSON.stringify(params));
  }
  document.querySelector('#songs').value = requests.filter(r => r.matched).length + ' / ' + requests.length;

  let total = 0, count = 0;
  for (const [suite, {queries, matches, differentOrder = []}] of Object.entries(suites)) {
    const hits = Object.keys(matches).length;
    const item = entry('suites', suite, hits + ' / ' + queries, hits);
    const url = 'https://github.com/tursodatabase/turso/blob/' + pin +
      '/sqlite/conformance/sqlite-sqltests/' + suite + '/default.sqltest';
    append(item, 'a', 'Source file ↗').href = url;
    if (hits) {
      const list = append(item, 'ul');
      for (const [test, line] of Object.entries(matches)) {
        const row = append(list, 'li');
        append(row, 'a', test).href = url + '#L' + line;
        if (differentOrder.includes(test)) append(row, 'span', ' · different order');
      }
    }
    count += hits;
    total += queries;
  }
  document.querySelector('#reads').value = count + ' / ' + total;
}
report().catch(() => {
  document.querySelector('#error').textContent = 'Could not load the results. Reload or follow the method link.';
});
