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

function showRows(item, name, {columns, rows}) {
  const table = append(item, 'table');
  table.setAttribute('aria-label', name + ' results');
  const header = append(append(table, 'thead'), 'tr');
  for (const column of columns) append(header, 'th', column).scope = 'col';
  const body = append(table, 'tbody');
  for (const cells of rows) {
    const row = append(body, 'tr');
    for (const value of cells) append(row, 'td', value === null ? 'NULL' : String(value));
  }
  if (!rows.length) append(append(body, 'tr'), 'td', 'No rows').colSpan = columns.length;
}

function openRequest() {
  const item = document.getElementById(location.hash.slice(1));
  if (item?.matches('#catalogue details, #issues details, #airports details')) {
    item.open = true;
    item.scrollIntoView();
  }
}

function application(list, score, requests, rows) {
  for (const {name, sql, params, matched, work, result} of requests) {
    const item = entry(list, name, matched ? 'Match' : 'Refused', matched);
    item.id = name.replaceAll(' ', '-');
    if (matched) {
      const amount = (n, unit) => n.toLocaleString('en-US') + ' ' + unit + (n === 1 ? '' : 's');
      append(item, 'p', amount(work.rows, 'row') + ' returned · ' + amount(work.pages, 'page') +
        ' visited · ' + amount(work.decoded, 'record') + ' decoded');
    }
    append(item, 'pre', sql + '\n\n' + JSON.stringify(params));
    if (matched) showRows(item, name, result ?? rows[name]);
  }
  document.getElementById(score).value = requests.filter(r => r.matched).length + ' / ' + requests.length;
}

async function report() {
  const [requests, {pin, suites}, rows, apps] = await Promise.all(
    [read('catalogue'), read('queries'), read('rows'), read('workloads')]);
  application('catalogue', 'songs', requests, rows);
  application('issues', 'tickets', apps.issues);
  application('airports', 'flights', apps.airports);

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
  window.addEventListener('hashchange', openRequest);
  openRequest();
}
report().catch(() => {
  document.querySelector('#error').textContent = 'Could not load the results. Reload or follow the method link.';
});
