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
  const anchor = location.hash.slice(1);
  // Return to the example's initial filter even after visiting a specific alternative.
  const target = new Map([['billing-states', 'state-ne'], ['country-ranges', 'band-full']]);
  const item = document.getElementById(target.get(anchor) ?? anchor);
  if (item?.matches('#credits-true, #credits-one, #billing-states input, #country-ranges input')) {
    const demo = item.closest('details');
    demo.open = true;
    item.checked = true;
    item.dispatchEvent(new Event('change', {bubbles: true}));
    demo.scrollIntoView();
    return;
  }
  if (item?.id === 'credit-rule') {
    const demo = item.closest('details');
    demo.open = true;
    document.getElementById('extremes').checked = true;
    document.getElementById('invert-credits').checked = false;
    const limit = document.getElementById('min-full');
    limit.checked = true;
    limit.dispatchEvent(new Event('change', {bubbles: true}));
    demo.scrollIntoView();
    return;
  }
  if (item?.matches('#import-distinct, #import-progress')) {
    const demo = item.closest('details');
    demo.open = true;
    document.getElementById('import-id').value = item.value === 'progress' ? 75 : 10;
    document.getElementById('import-null').checked = false;
    item.checked = true;
    item.dispatchEvent(new Event('change', {bubbles: true}));
    demo.scrollIntoView();
    return;
  }
  if (item?.matches('.page-replay, #engines, #title-range, #album-sizes, #album-credits, #parentheses, #queue, #compare-credits, #radio, #rates, #count-pages, #playlist-lengths, #inventory, #library, #title-sets, #credit-list, #extra, #navigation, #frames, #credits, #missing-credits, #spelling, #neighbors, #resume, #new-tracks, #albums, #duration, #filter, #picks, #elements, #records, #playlist-cuts, #discs, #totals, #ties, #limit, #tracks-never-sold, #self-titled, #catalogue details, #issues details, #airports details')) {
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

function showRootSplit(cases) {
  const steps = document.getElementById('root-steps');
  function show(value) {
    const {before, after, leaves, journal, records} = cases.find(item => item.free === Number(value));
    const size = before === after ? 'Stays at ' + after * 4 + ' KiB' : before * 4 + ' → ' + after * 4 + ' KiB';
    document.getElementById('root-length').textContent = size + ' · ' + after + ' pages after INSERT';
    const children = document.getElementById('root-children');
    children.replaceChildren();
    for (const [page, keys] of leaves) {
      const node = append(children, 'div', 'Page ' + page);
      const reused = page <= before;
      node.className = reused ? 'old' : 'new';
      append(node, 'strong', keys + ' keys');
      append(node, 'span', reused ? 'Reused' : 'Added');
    }
    document.getElementById('root-log').textContent =
      'Rollback journal · ' + journal.toLocaleString('en-US') + ' bytes to save pages ' + records.join(', ') + '.';
  }
  steps.addEventListener('change', ({target}) => {
    show(target.value);
    history.replaceState(null, '', '?free=' + target.value + '#root-split');
  });
  const requested = location.hash === '#root-split' && new URLSearchParams(location.search).get('free');
  const initial = Array.from(steps.querySelectorAll('input')).find(input => input.value === requested);
  if (initial) initial.checked = true;
  show(steps.querySelector(':checked').value);
  document.getElementById('root-replay').hidden = false;
}

function showReuse(stages) {
  const steps = document.getElementById('reuse-steps');
  const notes = {
    before: 'Page 14 holds just one entry. Page 10 has room for one more.',
    merge: 'The last job moves to page 10. Its old leaf merges with page 13, freeing page 14.',
    split: 'Another job arrives at the full first leaf. Page 10 splits and page 14 returns as its neighbor. The file stays the same size.',
  };
  function show(stage) {
    const {pages, root, leaves, free} = stages[stage];
    const keys = leaves.length - 1;
    const jobs = leaves.reduce((sum, [, count]) => sum + count, keys);
    document.getElementById('reuse-size').textContent = jobs + ' jobs · ' + pages + ' pages · ' + pages * 4 + ' KiB';
    document.getElementById('reuse-title').textContent =
      'Page ' + root + ' holds ' + keys + ' keys. The rest are in these leaves.';
    const list = document.getElementById('reuse-pages');
    list.replaceChildren();
    for (const [page, count] of leaves) {
      const leaf = append(list, 'li', 'p' + page);
      if (page === stages.merge.free) leaf.className = 'back';
      append(leaf, 'strong', String(count));
      leaf.append(count === 1 ? 'key' : 'keys');
    }
    if (free) {
      const spare = append(list, 'li', 'p' + free);
      spare.className = 'free';
      append(spare, 'strong', '0');
      spare.append('free');
    }
    document.getElementById('reuse-note').textContent = notes[stage];
  }
  steps.addEventListener('change', ({target}) => {
    show(target.value);
    history.replaceState(null, '', '?stage=' + target.value + '#page-reuse');
  });
  const requested = location.hash === '#page-reuse' && new URLSearchParams(location.search).get('stage');
  const initial = Array.from(steps.querySelectorAll('input')).find(input => input.value === requested);
  if (initial) initial.checked = true;
  show(steps.querySelector(':checked').value);
  document.getElementById('reuse-replay').hidden = false;
}

function showPriority({jobs, stops}) {
  const notes = {
    'write-1': 'The file header has changed. Both scans still find priority 7.',
    'write-3': 'The table now says 3. The index still says 7.',
    'write-8': 'The root holds a new separator key. Job 1 still has its old index entry.',
    'write-9': 'Page 9 has the new entry. The old one is still on page 11.',
    'write-10': 'Page 10 has taken the displaced key. Job 1 now accounts for the extra entry.',
    'write-11': 'Page 11 has dropped the old entry. Both scans agree, but SQLite can still undo the update.',
    synced: 'The database sync finished. The journal still exists, so SQLite restores priority 7.',
    commit: 'The writer has removed the journal. SQLite keeps priority 3.'
  };
  function show({step, table, index, rows, recovered}) {
    document.getElementById('job-table').textContent = table;
    document.getElementById('job-index').textContent = index.join(' and ');
    document.getElementById('job-rows').textContent = rows.toLocaleString('en-US');
    document.getElementById('job-recovered').textContent = recovered;
    document.getElementById('job-index').classList.toggle('extra', index.length > 1);
    document.getElementById('job-rows').classList.toggle('extra', rows > jobs);
    document.getElementById('job-note').textContent = notes[step];
  }
  replayStops('full-leaf', 'job', stops, 'write-10', show);
}

function showSplit({queues}) {
  const controls = document.getElementById('split-queues');
  const requested = location.hash === '#index-split' && new URLSearchParams(location.search).get('jobs');
  const selected = queues.find(q => q.jobs === Number(requested)) ?? queues.at(-1);
  for (const queue of queues) {
    const input = append(controls, 'input');
    input.type = 'radio';
    input.name = 'split-queue';
    input.id = 'queue-' + queue.jobs;
    input.checked = queue === selected;
    append(controls, 'label', queue.jobs.toLocaleString('en-US') + ' jobs').htmlFor = input.id;
    input.addEventListener('change', () => {
      const cut = document.querySelector('#split-cuts input:checked').value;
      const next = queue.stops.some(s => s.step === cut) ? cut : 'synced';
      saveReplay('index-split', next, queue.jobs);
      showSplitQueue(queue);
    });
  }
  showSplitQueue(selected);
}

function showSplitQueue({job, jobs, beforePages, sqlitePages, stops}) {
  const format = n => n.toLocaleString('en-US');
  const grows = beforePages < stops.at(-1).pages;
  const explanation = {
    1400: 'This move used to add a twelfth page. Sharing keys across three leaves now keeps the file at eleven.',
    1699: 'Removing job 1900 before the move leaves 18 bytes free on the third leaf. The ten-byte entry fits.',
    1700: 'Each of the first three leaves has eight bytes free. The ten-byte entry forces a split.'
  };
  document.getElementById('split-edit').textContent =
    `Job ${job} moves from priority ${format(stops[0].priority)} to ${format(stops.at(-1).priority)}. ` + explanation[jobs];
  document.getElementById('split-size').textContent =
    `${beforePages} pages before the edit · ${sqlitePages} pages if SQLite makes the edit`;
  const notes = {
    'write-1': grows ? 'The header already names page 14. The file still ends at page 13.'
      : 'The header has a new change counter. The page count stays the same.',
    [stops[1].step]: 'The table now holds the new priority. The journal still holds the original table page.',
    [stops[2].step]: grows ? 'The index root points to page 14. That page does not exist yet.'
      : 'The index root has new separator keys. The leaves still hold their old entries.',
    [stops[3].step]: grows ? 'Page 9 holds the left half of the split. Its new neighbor is still missing.'
      : 'The first leaf holds the new entry. Its last key moved up to the root.',
    [stops[4].step]: grows ? 'Page 12 has given a key to the root. The next write will grow the file.'
      : 'The second leaf takes a key from the old root and gives its last key to the new root.',
    [stops[5].step]: grows ? 'Page 14 now holds the right half. SQLite uses the journal to restore the old file length.'
      : 'The third leaf takes a key from the old root. All three leaves fit in the original file.',
    synced: grows ? 'All 14 pages survived the stop. The journal still exists, so SQLite rolls back the edit and removes page 14.'
      : 'The writer synced the database. SQLite still finds the journal and restores the old priority.',
    commit: grows ? 'The writer deleted the journal. SQLite keeps page 14 and the new priority.'
      : 'The writer deleted the journal. SQLite keeps the new priority without adding a page.'
  };
  if (jobs === 1699) notes['write-12'] = 'Page 12 gave job 2633 to the root to replace job 2634. Seven pages changed in place.';
  function bar(id, count, total, writes = []) {
    const row = document.getElementById(id);
    row.replaceChildren();
    const strip = append(row, 'span');
    strip.setAttribute('aria-hidden', 'true');
    for (let n = 1; n <= total; ++n) {
      const cell = append(strip, 'i', n <= count ? n : '');
      if (n > count) cell.className = 'missing';
      if (writes.includes('write-' + n)) cell.className = 'written';
    }
    append(row, 'strong', count + ' pages');
  }
  replayStops('index-split', 'split', stops, 'synced', stop => {
    const {step, header, pages, recoveredPages, priority} = stop;
    const writes = stops.slice(0, stops.indexOf(stop) + 1).map(s => s.step).filter(s => s.startsWith('write-'));
    bar('split-header', header, header);
    bar('split-pages', pages, header, writes);
    bar('split-recovered', recoveredPages, header);
    document.getElementById('split-count').textContent = `${writes.length} of ${stops.length - 2} pages written`;
    document.getElementById('split-result').textContent = `Priority on restart · ${format(priority)}`;
    document.getElementById('split-note').textContent = notes[step];
  }, jobs);
}

function saveReplay(anchor, cut, jobs) {
  const url = new URL(location.href);
  if (jobs && jobs !== 1700) url.searchParams.set('jobs', jobs);
  else url.searchParams.delete('jobs');
  url.searchParams.set('cut', cut);
  url.hash = anchor;
  history.replaceState(history.state, '', url);
}

function replayStops(anchor, prefix, stops, fallback, show, jobs) {
  const controls = document.getElementById(prefix + '-cuts');
  controls.replaceChildren(controls.querySelector('legend'));
  controls.classList.toggle('nine', stops.length === 9);
  const initial = location.hash === '#' + anchor && new URLSearchParams(location.search).get('cut');
  const selected = stops.find(s => s.step === initial) ?? stops.find(s => s.step === fallback);
  for (const stop of stops) {
    const input = append(controls, 'input');
    input.type = 'radio';
    input.name = prefix + '-stop';
    input.id = prefix + '-' + stop.step;
    input.value = stop.step;
    input.checked = stop === selected;
    const label = {synced: 'Sync', commit: 'Commit'}[stop.step] ?? stop.step.replace('write-', 'Page ');
    append(controls, 'label', label).htmlFor = input.id;
    input.addEventListener('change', () => {
      show(stop);
      saveReplay(anchor, stop.step, jobs);
    });
  }
  show(selected);
  document.getElementById(prefix + '-replay').hidden = false;
}

function showExclusions(cases) {
  const control = document.getElementById('exclude-null');
  const code = document.getElementById('exclusion-sql');
  function display() {
    const {sql, params, count} = cases[control.checked ? 1 : 0];
    document.getElementById('excluded').textContent = count + ' artists';
    document.getElementById('exclusion-note').textContent = control.checked
      ? 'A name passes when no known credit matches it exactly.'
      : 'A single NULL makes a missing name an unknown result. WHERE keeps only true results.';
    code.textContent = '';
    for (const line of sql.replace('?', params[0]).split('\n')) {
      if (code.textContent) code.append('\n');
      if (line.includes('IS NOT NULL')) append(code, 'mark', line);
      else code.append(line);
    }
  }
  document.querySelector('#credit-list fieldset').addEventListener('change', display);
  display();
}

function showTitles(sets) {
  const choices = [...document.querySelectorAll('#title-sets input')];
  const rows = document.getElementById('title-rows');
  const code = document.getElementById('set-sql');
  function display() {
    const result = sets[choices.findIndex(input => input.checked)];
    rows.replaceChildren();
    showRows(rows, 'Matching titles', result);
    rows.scrollTop = 0;
    document.getElementById('title-count').textContent = result.rows.length + ' titles';
    const args = result.params[Symbol.iterator]();
    const query = result.sql.replaceAll('?', () => args.next().value);
    code.replaceChildren();
    for (const part of query.split(/^(INTERSECT|EXCEPT)$/m)) {
      if (part === 'INTERSECT' || part === 'EXCEPT') append(code, 'mark', part);
      else code.append(part);
    }
  }
  document.querySelector('#title-sets fieldset').addEventListener('change', display);
  display();
}

function duration(ms, digits) {
  const seconds = (ms % 60000 / 1000).toFixed(digits).padStart(digits ? digits + 3 : 2, '0');
  return Math.floor(ms / 60000) + ':' + seconds;
}

function showRadio({sql, slots}) {
  const dial = document.getElementById('airtime');
  const list = document.getElementById('rotation');
  const code = document.getElementById('radio-sql');
  const [start, middle, limit, end] = sql.split('?');
  function display() {
    const {ms, rows} = slots.find(slot => slot.ms === dial.valueAsNumber);
    document.getElementById('slot-time').value = duration(ms, 0);
    dial.setAttribute('aria-valuetext', Math.floor(ms / 60000) + ' minutes ' + ms % 60000 / 1000 + ' seconds');
    list.replaceChildren();
    for (const [, song, album, length, left] of rows) {
      const item = append(list, 'li');
      append(item, 'strong', song);
      append(item, 'span', album);
      const time = append(item, 'small', duration(length, 3) + ' · ');
      append(time, 'b', left + ' ms left');
    }
    code.replaceChildren(start);
    append(code, 'mark', String(ms));
    code.append(middle);
    append(code, 'mark', String(ms));
    code.append(limit, String(rows.length), end);
  }
  dial.addEventListener('input', display);
  display();
}

function showParentheses({sql, examples}) {
  const track = document.getElementById('parens-track');
  const loose = document.getElementById('drop-parens');
  const code = document.getElementById('parens-sql');
  const sample = document.getElementById('parens-rows');
  for (const item of examples) {
    append(track, 'option', item.id + ' · ' + item.track).value = String(item.id);
  }
  function display() {
    const item = examples[track.selectedIndex];
    const mode = Number(loose.checked);
    const {work, first} = item.cases[mode];
    document.getElementById('parens-album').textContent = 'Album · ' + item.album;
    document.getElementById('parens-result').textContent = work.rows + (work.rows === 1 ? ' match' : ' matches');
    document.getElementById('parens-work').textContent =
      work.decoded.toLocaleString('en-US') + ' records decoded · ' + work.pages + ' page visits';
    code.replaceChildren();
    const query = sql[mode].replace('?', String(item.id)).replaceAll('?', "'%live%'");
    for (const piece of query.split(/([()]|\bOR\b|\bAND\b)/)) {
      if (/^([()]|OR|AND)$/.test(piece)) append(code, 'mark', piece);
      else code.append(piece);
    }
    sample.replaceChildren();
    if (work.rows > first.length) append(sample, 'small', 'First ' + first.length + ' matches in track ID order');
    showRows(sample, 'Track search', {columns: ['ID', 'Track', 'Album'], rows: first});
  }
  track.addEventListener('change', display);
  loose.addEventListener('change', display);
  display();
}

// Each comparison is a recorded SQL result. The accompanying WHERE
// queries independently check the highlighted track IDs.
function showComparisons({operators, rows}) {
  const select = document.getElementById('credit-op');
  const result = document.getElementById('credit-pairs');
  const sql = document.getElementById('compare-sql');
  for (const op of operators) append(select, 'option', op);
  function display() {
    const column = 3 + select.selectedIndex;
    const values = rows.map(row => [row[0], row[1], row[2] ? 'Missing' : 'Listed', row[column]]);
    const matches = values.filter(row => row[3] === 1).length;
    document.getElementById('credit-matches').value = matches + ' of ' + rows.length + ' tracks match';
    sql.textContent = 'SELECT t.TrackId, t.Name\nFROM Track t JOIN Track p\n  ON p.TrackId = t.TrackId - 1\n' +
                      'WHERE t.TrackId BETWEEN 60 AND 70\n  AND t.Composer\n      ';
    append(sql, 'mark', select.value);
    sql.append(' p.Composer\nORDER BY t.TrackId');
    result.replaceChildren();
    showRows(result, 'Composer comparison', {columns: ['ID', 'Track', 'Credit', 'Result'], rows: values});
    result.querySelectorAll('tbody tr').forEach((tr, i) => tr.classList.toggle('hit', values[i][3] === 1));
  }
  select.addEventListener('change', display);
  display();
}

function showQueue({sql, pages}) {
  const owner = document.getElementById('queue-owner');
  const cost = document.querySelector('#queue-cost tbody');
  const result = document.getElementById('queue-rows');
  for (const page of pages) append(owner, 'option', page.name);
  function display() {
    const {params, index, table, scan, rows} = pages[owner.selectedIndex];
    const values = params.map(x => x === null ? 'NULL' : typeof x === 'string' ? "'" + x + "'" : String(x));
    showClause(document.getElementById('queue-sql'), sql, values, 'owner_id');
    cost.replaceChildren();
    for (const cells of [['Scan', 0, scan[1], scan[0]], ['Index', index[1], table[1], index[0] + table[0]]]) {
      const row = append(cost, 'tr');
      for (const value of cells) append(row, 'td', String(value));
    }
    result.replaceChildren();
    showRows(result, 'Issue queue', {columns: ['ID', 'Issue', 'Priority'], rows});
  }
  owner.addEventListener('change', display);
  display();
}

function showRates({sql, compact, songs}) {
  const choices = [...document.querySelectorAll('#rates fieldset input')];
  const cutoff = document.getElementById('rate-limit');
  const chart = document.getElementById('rate-chart');
  const code = document.getElementById('rate-sql');
  const peak = Math.max(...songs.flatMap(song => song.rows.map(row => row[3])));
  function display() {
    const song = songs[choices.findIndex(input => input.checked)];
    chart.replaceChildren();
    for (const [album, bytes, ms, rate] of song.rows) {
      if (cutoff.checked && rate >= 25) continue;
      const bar = append(chart, 'li');
      bar.style.setProperty('--rate', (100 * rate / peak) + '%');
      append(bar, 'strong', album);
      const size = (bytes / 1000000).toFixed(2);
      const stats = append(bar, 'span', duration(ms, 3) + ' · ' + size + ' MB · ');
      append(stats, 'b', rate + ' kB/s');
    }
    const [before, after, end] = (cutoff.checked ? compact : sql).split('?');
    code.replaceChildren(before);
    append(code, 'mark', "'" + song.title.replaceAll("'", "''") + "'");
    code.append(after);
    if (cutoff.checked) {
      append(code, 'mark', '25');
      code.append(end);
    }
  }
  cutoff.addEventListener('change', display);
  document.querySelector('#rates fieldset').addEventListener('change', display);
  display();
}

function showPlaylistLengths({sql, cases}) {
  const table = document.querySelector('#playlist-lengths tbody');
  const query = document.getElementById('lengths-sql');
  const notes = [
    'One of the three picks runs over four minutes. Both shorter picks lack a composer credit.',
    'Tracks 60 and 70 still match. Any of the other nine could be the missing pick, so IN returns NULL for each.',
    'Every duration compared with NULL gives NULL. Only the split between three picks and eight other tracks remains.'
  ];
  function display() {
    const i = Array.from(document.querySelectorAll('#playlist-lengths input')).findIndex(input => input.checked);
    const {params, rows} = cases[i];
    query.replaceChildren();
    sql.split('?').forEach((chunk, pos) => {
      if (pos) append(query, 'mark', String(params[pos - 1] ?? 'NULL'));
      query.append(chunk);
    });
    table.replaceChildren();
    const total = rows.reduce((sum, row) => sum + row[2], 0);
    for (const [picked, long, tracks, missing] of rows) {
      const tr = append(table, 'tr');
      for (const flag of [picked, long]) {
        const td = append(tr, 'td', flag === null ? 'NULL' : flag ? 'Yes' : 'No');
        if (flag === null) td.className = 'unknown';
      }
      append(tr, 'td', String(tracks)).style.setProperty('--bar', (100 * tracks / total) + '%');
      append(tr, 'td', String(missing));
    }
    document.getElementById('lengths-note').textContent = notes[i];
  }
  document.querySelector('#playlist-lengths fieldset').addEventListener('change', display);
  display();
}

function showInventory({rows, examples}) {
  const table = document.querySelector('#inventory tbody');
  const format = n => n.toLocaleString('en-US');
  const visits = rows.reduce((sum, row) => sum + row.pages, 0);
  function display() {
    const i = document.getElementById('count-rows').checked ? 1 : 0;
    const decoded = rows.reduce((sum, row) => sum + row.decoded[i], 0);
    document.getElementById('inventory-work').textContent =
      format(decoded) + ' records decoded · ' + visits + ' page visits';
    document.getElementById('inventory-sql').textContent =
      examples[i].replace(',', ',\n       ').replace(' FROM ', '\nFROM ');
    document.getElementById('inventory-note').textContent = i
      ? 'RattleSQL adds up the row counts on the leaf pages and attaches each table name once.'
      : 'COUNT(Name) skips NULLs. RattleSQL checks all 3,503 tracks and finds a name on every one.';
    table.replaceChildren();
    for (const row of rows) {
      const tr = append(table, 'tr');
      append(tr, 'td', row.name);
      append(tr, 'td', format(row.count));
      const cost = append(tr, 'td', format(row.decoded[i]));
      cost.style.setProperty('--bar', (100 * row.decoded[i] / rows[0].count) + '%');
    }
  }
  document.querySelector('#inventory fieldset').addEventListener('change', display);
  display();
}

function showLibrary({sql, pages}) {
  const choices = [...document.querySelectorAll('#library input')];
  const rows = document.getElementById('library-rows');
  const code = document.getElementById('library-sql');
  function display() {
    const result = pages[choices.findIndex(input => input.checked)];
    rows.replaceChildren();
    showRows(rows, 'Library', result);
    const {decoded, pages: visits, rows: count} = result.work;
    document.getElementById('library-work').textContent =
      'RattleSQL read ' + decoded.toLocaleString('en-US') + ' records in ' + visits +
      ' page visits to return ' + count + ' rows.';
    const args = result.params[Symbol.iterator]();
    const query = sql.replaceAll('?', () => {
      const value = args.next().value;
      return typeof value === 'string' ? "'" + value.replaceAll("'", "''") + "'" : value;
    });
    const last = query.lastIndexOf('\n');
    code.textContent = query.slice(0, last + 1);
    append(code, 'mark', query.slice(last + 1));
  }
  document.querySelector('#library fieldset').addEventListener('change', display);
  display();
}

function showCounts(pages) {
  const choices = [...document.querySelectorAll('#count-pages input')];
  const cells = document.querySelectorAll('#count-pages td');
  const code = document.getElementById('count-sql');
  function display() {
    const {sql, params, sqlite, turso, visits} = pages[choices.findIndex(input => input.checked)];
    const rows = result => result.length ? result.flat().join(' · ') : 'No rows';
    cells[0].textContent = cells[1].textContent = rows(sqlite);
    cells[2].textContent = rows(turso);
    cells[2].classList.toggle('different', cells[2].textContent !== cells[0].textContent);
    let i = 0;
    const [body, limit] = sql.replaceAll('?', () => params[i++]).split('\nLIMIT ');
    code.textContent = body;
    if (limit) append(code, 'mark', '\nLIMIT ' + limit);
    document.getElementById('count-work').textContent = visits === 3
      ? 'RattleSQL stops after 3 page visits. It skips the genre count.'
      : 'RattleSQL visits 7 index pages for all three counts.';
  }
  for (const input of choices) input.addEventListener('change', display);
  display();
}

function showPlans({unsold, decoded, plans}) {
  document.getElementById('unsold').textContent = unsold.toLocaleString('en-US');
  document.getElementById('decoded').textContent = decoded.toLocaleString('en-US');
  const choices = document.getElementById('plans');
  const titles = ['Both tables', 'InvoiceLine index', 'Both indexes', 'Automatic'];
  const max = Math.max(...plans.map(plan => plan.pages));
  plans.forEach(({sql, pages}, i) => {
    const input = append(choices, 'input');
    input.type = 'radio';
    input.name = 'access';
    input.id = 'plan-' + i;
    const label = append(choices, 'label');
    label.htmlFor = input.id;
    label.style.setProperty('--width', (100 * pages / max) + '%');
    append(label, 'span', pages + ' pages');
    label.append(titles[i]);
    const display = () => { document.getElementById('plan-sql').textContent = sql; };
    input.addEventListener('change', display);
    if (i === plans.length - 1) {
      input.checked = true;
      display();
    }
  });
}

function showArtists({plans, hits}) {
  const panel = document.getElementById('self-titled');
  const makeMap = (id, field, slot) => {
    const grid = document.getElementById(id);
    const size = Math.max(...plans.map(p => p[field]));
    const names = new Map(hits.map(hit => [hit[slot], hit[2]]));
    for (let n = 1; n <= size; n++) {
      const dot = append(grid, 'i');
      if (names.has(n)) {
        dot.className = 'hit';
        dot.title = names.get(n);
      }
    }
    return grid;
  };
  const artists = makeMap('artists', 'artists', 0);
  const albums = makeMap('album-map', 'albums', 1);
  const sql = document.getElementById('artist-sql');
  const display = () => {
    const mode = panel.querySelector('[name=outer]:checked').value;
    const clause = panel.querySelector('[name=clause]:checked').value;
    const plan = plans.find(p => p.join === mode && p.filter === clause);
    artists.classList.toggle('filtered', plan.artists === hits.length);
    albums.classList.toggle('filtered', plan.albums === hits.length);
    document.getElementById('artist-count').value = plan.rows + ' rows';
    document.getElementById('artist-total').textContent = plan.artists + ' artists';
    document.getElementById('album-total').textContent = plan.albums + ' albums';
    sql.replaceChildren();
    for (const part of plan.sql.split(/\b(LEFT|RIGHT|FULL|WHERE|AND)\b/)) {
      if (part === mode || part === clause) append(sql, 'mark', part);
      else sql.append(part);
    }
    const kept = {
      LEFT: 'LEFT keeps 264 more artists. Their album columns are NULL.',
      RIGHT: 'RIGHT keeps 336 more albums. Their artist columns are NULL.',
      FULL: 'FULL also keeps 264 artists and 336 albums without a title match. Each gets a row of its own.'
    };
    document.getElementById('artist-note').textContent = clause === 'WHERE'
      ? 'WHERE compares names after the join. Different names and NULLs both drop out, leaving 11 pairs.'
      : 'Eleven pairs match on both artist ID and title. ' + kept[mode];
  };
  panel.addEventListener('change', display);
  display();
}

function showCredits({tables, cases, sql}) {
  const controls = document.querySelector('#credits fieldset');
  const inputs = Array.from(controls.querySelectorAll('input'));
  const code = document.getElementById('credit-sql');
  const trees = document.getElementById('credit-trees');
  const results = document.getElementById('credit-rows');
  const display = () => {
    const i = inputs.findIndex(input => input.checked);
    const {ids, rows, work} = cases[i];
    const [before, after] = sql.split('?, ?, ?');
    code.textContent = before;
    append(code, 'mark', ids.join(', '));
    code.append(after);
    let records = 0;
    trees.replaceChildren();
    work.forEach(([pages, count], n) => {
      records += count;
      const line = append(trees, 'li', tables[n]);
      line.setAttribute('aria-label', tables[n] + ' · ' + count + ' records · ' + pages + ' page visits');
      const marks = append(line, 'span');
      for (let j = 0; j < ids.length; j++) append(marks, 'i').classList.toggle('read', j < count);
      line.append(pages + ' pages');
    });
    document.getElementById('credit-work').value = records + ' records decoded';
    results.replaceChildren();
    showRows(results, 'Track credits', {columns: tables, rows});
    document.getElementById('credit-note').textContent = [
      'All three tracks point to one album and one artist.',
      'Two albums, still one artist. Both albums point to AC/DC.',
      'Every track has a different album and artist. Each table still takes two page visits.',
      'None of these track IDs exists. The reader can skip Album and Artist entirely.'
    ][i];
  };
  controls.addEventListener('change', display);
  display();
}

function showPageVisits(grid, label, work, total) {
  grid.replaceChildren();
  for (let i = 0; i < total; i++) {
    append(grid, 'i').classList.toggle('read', i < work.pages);
  }
  label.textContent = work.pages + ' page visits · ' +
    work.decoded.toLocaleString('en-US') + ' records decoded';
}

function showMissingCredits(orders) {
  const total = Math.max(...orders.map(item => item.work.pages));
  const notes = [
    'Track 63 is the first gap. Tracks 64 and 65 make three. Every later ID would come after them.',
    'Start at the other end. The third gap turns up just eight tracks into the scan.',
    'The next title could come before all three. The reader has to check every track.',
    'Only 63 and 64 lack credits in this range. Track 1 takes the last spot because it has the lowest ID.',
    'Album 85 has two gaps. With the index turned off, finding its 14 songs means checking all 3,503 tracks.',
    'The same three songs in four visits. Two index pages locate the 14 tracks on two table pages. The planner picks this index on its own.'
  ];
  function display() {
    const i = document.querySelector('#missing-credits input:checked').value;
    const run = orders[i];
    showPageVisits(document.getElementById('gap-pages'), document.getElementById('gap-work'), run.work, total);
    document.getElementById('gap-note').textContent = notes[i];
    const highlight = run.sql.includes('INDEXED') ? 'FROM Track' : run.sql.includes('WHERE') ? 'WHERE' : 'ORDER BY';
    showClause(document.getElementById('gap-sql'), run.sql, run.params, highlight);
    const list = document.getElementById('gap-rows');
    list.replaceChildren();
    showRows(list, 'Composer credits', run);
    list.querySelectorAll('tbody tr').forEach((row, i) => row.classList.toggle('missing', run.rows[i][2] === 1));
  }
  document.querySelector('#missing-credits fieldset').addEventListener('change', display);
  display();
}

function showLimits(plans) {
  const controls = document.querySelector('#limit .controls');
  const amount = controls.querySelector('.amount');
  for (let n = 1; n <= plans[0].work.length; n++) {
    const choice = append(amount, 'input');
    choice.type = 'radio';
    choice.name = 'limit';
    choice.id = 'limit-' + n;
    choice.value = n;
    choice.checked = n === 4;
    append(amount, 'label', String(n)).htmlFor = choice.id;
  }
  const grid = document.getElementById('limit-grid');
  const list = document.getElementById('limit-rows');
  const sql = document.getElementById('limit-sql');
  for (let id = 1; id <= 100; id++) append(grid, 'i');
  const display = () => {
    const sorted = document.getElementById('title-order').checked;
    const n = Number(amount.querySelector(':checked').value);
    const plan = plans[Number(sorted)];
    const [read, pages] = plan.work[n - 1];
    const rows = plan.rows.slice(0, n);
    document.getElementById('limit-work').value =
      read + ' tracks read · ' + pages + (pages === 1 ? ' page' : ' pages');
    list.replaceChildren();
    for (const [id, title] of rows) {
      const li = append(list, 'li');
      append(li, 'b', String(id));
      li.append(title);
    }
    for (let i = 0; i < grid.children.length; i++) {
      const tile = grid.children[i];
      tile.classList.toggle('read', i < read);
      tile.classList.toggle('returned', rows.some(([id]) => id === i + 1));
    }
    const cut = plan.sql.lastIndexOf(sorted ? 'ORDER BY' : 'LIMIT');
    sql.textContent = plan.sql.slice(0, cut);
    append(sql, 'mark', plan.sql.slice(cut).replace('?', n));
    document.getElementById('limit-note').textContent = n > rows.length
      ? 'There is no seventh match. Both plans read all 100 tracks to find out.'
      : sorted ? 'A title near the end can still come first alphabetically. The sort needs all 100 tracks.'
      : 'This scan stops at track ' + read + '. Only an outer ORDER BY guarantees the result order.';
  };
  controls.addEventListener('change', display);
  display();
}

function showClause(code, sql, params, keyword) {
  let i = 0;
  const query = sql.replaceAll('?', () => params[i++]);
  const start = query.indexOf(keyword);
  const end = query.indexOf('\n', start);
  code.textContent = query.slice(0, start);
  append(code, 'mark', query.slice(start, end));
  code.append(query.slice(end));
}

function showFilter(runs) {
  const body = document.getElementById('filter-rows');
  const code = document.getElementById('filter-sql');
  const note = document.getElementById('filter-note');
  function display() {
    const mode = document.querySelector('#filter input:checked').value;
    const {sql, params, rows} = runs[mode];
    document.getElementById('filter-result').textContent = mode === 'count' ? 'Known' : 'Long';
    const current = rows.findIndex(([id]) => id === 12);
    const frame = rows.slice(current - 2, current + 1);
    const [a, b, c] = frame.map(([id]) => id);
    body.replaceChildren();
    for (const track of rows) {
      const [id, ms, count] = track;
      const seconds = Math.floor(ms / 1000);
      const row = append(body, 'tr');
      append(row, 'th', id).scope = 'row';
      append(row, 'td', Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0'));
      append(row, 'td', String(count));
      if (frame.includes(track)) {
        row.className = id === 12 ? 'next' : 'inside';
        if (mode === 'filter' && ms < params[0]) row.classList.add('skipped');
      }
    }
    note.textContent = `Tracks ${a}, ${b} and ${c} give a count of ${rows[current][2]}. ` + {
      filter: 'Track 11 takes a spot, but at 3:19 it falls short of the cutoff.',
      where: 'WHERE removes the shorter songs first. Track 1 moves into the frame.',
      sum: 'SUM adds 1 + 0 + 1. Track 11 contributes zero.',
      count: 'COUNT includes the zero for track 11. All three lengths are known.',
    }[mode];
    showClause(code, sql, params, {filter: 'FILTER', where: 'AND', sum: 'sum(', count: 'count('}[mode]);
  }
  document.querySelector('#filter fieldset').addEventListener('change', display);
  display();
}

function showPicks(runs) {
  const body = document.getElementById('picks-rows');
  const code = document.getElementById('picks-sql');
  const note = document.getElementById('picks-note');
  function display() {
    const cutoff = document.querySelector('#picks input:checked').value;
    const {sql, params, rows} = runs[cutoff];
    body.replaceChildren();
    for (const [album, songs, ids] of rows) {
      const row = append(body, 'tr');
      append(row, 'th', album).scope = 'row';
      append(row, 'td', songs);
      append(row, 'td', ids ?? 'NULL');
      if (album <= 2) row.className = 'next';
    }
    note.textContent = (rows[0][2] === '[]'
      ? 'Album 1 qualifies, but no song lasts six minutes. Its playlist is empty.'
      : 'Album 1 qualifies and four songs make the cut.') +
      ' Album 2 has only one song, so CASE returns NULL.';
    showClause(code, sql, params, 'FILTER');
  }
  document.querySelector('#picks fieldset').addEventListener('change', display);
  display();
}

function showTitleTotals({sql, albums}) {
  const notes = {
    100: 'Iron Maiden numbers every track. The prefixes 01 through 09 add up to 45.',
    112: 'Only “22 Acacia Avenue” contributes a number. All eight titles count toward the average of 2.75.',
    1: 'Ten titles, ten zeroes. The average is 0.0.',
    0: 'No tracks match. SUM and AVG return NULL. TOTAL still returns 0.0.',
  };
  const real = n => Number.isInteger(n) ? n.toFixed(1) : n;
  function display() {
    const album = document.querySelector('#totals input:checked').value;
    const {totals, tracks, windows} = albums[album];
    const list = document.getElementById('title-list');
    list.replaceChildren();
    showRows(list, 'Track', {
      columns: ['Title', 'Value', 'So far'],
      rows: tracks.map(([, name, n], i) => [name, real(n), real(windows[i][0])]),
    });
    document.getElementById('title-sql').textContent = sql.replace('?', album);
    const stats = document.getElementById('title-stats');
    stats.replaceChildren();
    showRows(stats, 'Album', {
      columns: ['Tracks', 'SUM', 'AVG', 'TOTAL'],
      rows: [[totals[0], ...totals.slice(1).map(real)]],
    });
    document.getElementById('title-note').textContent = notes[album];
  }
  document.querySelector('#totals fieldset').addEventListener('change', display);
  display();
}

function showRecords(runs) {
  const notes = {
    IDs: 'The album index holds both IDs. The track table stays closed.',
    details: 'Two index pages locate the tracks. Two table pages supply the titles and durations.',
    ends: 'The reader builds the same ten records, then sends only the first and last titles. The page count stays the same.',
    scan: 'The same ten tracks come back, byte for byte. The reader checks all 3,503 tracks.',
  };
  function display() {
    const name = document.querySelector('#records input:checked').value;
    const {sql, params, rows, work} = runs[name];
    showPageVisits(document.getElementById('record-pages'), document.getElementById('record-work'),
      work, runs.scan.work.pages);
    document.getElementById('record-note').textContent = notes[name];
    const value = rows[0][0];
    const result = JSON.parse(value);
    document.getElementById('record-bytes').textContent = new TextEncoder().encode(value).length + ' bytes';
    document.getElementById('record-caption').textContent = name === 'ends' ? 'Both titles' : 'First of ten tracks';
    document.getElementById('record-result').textContent = JSON.stringify(name === 'ends' ? result : result[0], null, 2);
    const clause = {IDs: "'id'", details: "'title'", ends: 'json_extract', scan: 'NOT INDEXED'}[name];
    showClause(document.getElementById('record-sql'), sql, params, clause);
  }
  document.querySelector('#records fieldset').addEventListener('change', display);
  display();
}

function showDiscs({sql, request, runs}) {
  const list = document.getElementById('disc-rows');
  const code = document.getElementById('disc-sql');
  function display() {
    const i = document.querySelector('#discs input:checked').value;
    const {root, rows, work} = runs[i];
    list.replaceChildren();
    showRows(list, 'Track lookup', {columns: ['Path', 'ID', 'Title'], rows});
    const query = sql.replace('?', () => "'" + request + "'");
    const cut = query.indexOf('?');
    code.textContent = query.slice(0, cut);
    append(code, 'mark', "'" + root + "'");
    code.append(query.slice(cut + 1));
    document.getElementById('disc-work').textContent = work.pages + ' page visits · ' +
      work.decoded + (work.decoded === 1 ? ' record' : ' records') + ' decoded';
    document.getElementById('disc-note').textContent = [
      'Track 54 appears twice. One lookup supplies both titles.',
      'Both songs are on the same leaf page. The other visit is to the root of Track.',
      'The two IDs lead to different pages. Only track 54 has a title.',
      'The request includes 9999. The left join keeps its place and returns NULL for the title.',
      'There is no third disc in the request. The reader can skip Track entirely.'
    ][i];
  }
  document.querySelector('#discs fieldset').addEventListener('change', display);
  display();
}

function showPlaylist(elements) {
  const tracks = JSON.parse(elements.records.details.rows[0][0]);
  const body = document.getElementById('playlist-rows');
  function display() {
    const choice = document.querySelector('#playlist-cuts input:checked').value;
    const {sql, params, rows, work, removed} = elements.playlist[choice];
    const remaining = JSON.parse(rows[0][0]);
    body.replaceChildren();
    tracks.forEach(({title}, i) => {
      const row = append(body, 'tr');
      const cut = removed.indexOf(title);
      append(row, 'td', String(i));
      const cell = append(row, 'td');
      if (cut < 0) {
        cell.textContent = title;
        append(row, 'td', String(remaining.indexOf(title)));
      } else {
        row.className = 'cut';
        append(cell, 'del', title);
        append(row, 'td', 'Cut ' + (cut + 1));
      }
    });
    showClause(document.getElementById('playlist-sql'), sql, params, "'$[");
    const [a, b] = removed.map(song => tracks.findIndex(track => track.title === song));
    const move = a < b ? 'moves from ' + b + ' to ' + (b - 1) : 'stays at ' + b;
    document.getElementById('playlist-note').textContent =
      'Cut “' + removed[0] + '” first. “' + removed[1] + '” ' + move + '.';
    document.getElementById('playlist-work').textContent =
      remaining.length + ' songs left · ' + work.pages + ' page visits · file unchanged';
  }
  document.querySelector('#playlist-cuts fieldset').addEventListener('change', display);
  display();
}

function showElements(runs) {
  function display() {
    const [name, highlight, note] = {
      'as-json': ['nested arrays', '->', 'Each list is an array. Its first element is a track ID.'],
      'as-text': ['quoted arrays', '->>', 'Each list is a string. Its first character is the opening bracket.'],
      'as-each': ['format each', 'json_pretty', 'Formatting each list turns it into text. The outer array stores three strings.'],
      'as-last': ['format last', 'json_pretty', 'Grouping the arrays first keeps the IDs as numbers. Format the result once at the end.']
    }[document.querySelector('#elements input:checked').id];
    const {sql, params, rows} = runs[name];
    const albums = rows[0][0];
    const first = JSON.parse(albums)[1][0];
    document.getElementById('element-result').textContent = albums;
    document.getElementById('element-first').textContent = '// ' + JSON.stringify(first);
    document.getElementById('element-note').textContent = note;
    showClause(document.getElementById('element-sql'), sql, params, highlight);
  }
  document.querySelector('#elements fieldset').addEventListener('change', display);
  display();
}

function showDuration(runs) {
  const body = document.getElementById('duration-rows');
  const note = document.getElementById('duration-note');
  const code = document.getElementById('duration-sql');
  function display() {
    const exact = document.getElementById('exact-time').checked;
    const {sql, params, rows} = runs[exact ? 'exact time' : 'whole minutes'];
    const limit = runs['exact time'].params[1];
    body.replaceChildren();
    for (const [album, songs, minutes, ms] of rows) {
      const row = append(body, 'tr');
      append(row, 'th', album).scope = 'row';
      append(row, 'td', songs);
      append(row, 'td', minutes + ':' + (ms / 1000).toFixed(3).padStart(6, '0'));
      if (minutes * 60000 + ms > limit) row.className = 'next';
    }
    note.textContent = exact
      ? 'Only albums 2 and 3 fit. HAVING checks the full duration before the table displays minutes and seconds.'
      : 'Four albums pass. Album 1 runs over by 415 milliseconds and album 4 by 53.259 seconds.';
    showClause(code, sql, params, 'HAVING');
  }
  document.querySelector('#duration fieldset').addEventListener('change', display);
  display();
}

// The scalar query supplies the counts. The FILTER view supplies the
// individual album IDs that explain why the two counts can add up to nine.
function showAlbumTotals(run, cutoff, albums) {
  const [started, remaining, done, todo] = run.rows[cutoff][0];
  document.getElementById('import-started').textContent = started;
  document.getElementById('import-remaining').textContent = remaining;
  document.getElementById('import-done').textContent = done;
  document.getElementById('import-todo').textContent = todo;
  document.querySelector('#import-sets .bar').style.setProperty('--share', 100 * done / (done + todo) + '%');
  const lists = document.querySelectorAll('#import-sets ol');
  for (const list of lists) list.replaceChildren();
  const both = [];
  for (const [album, size, left] of albums) {
    const partial = left > 0 && left < size;
    if (partial) both.push(album);
    for (const [i, present] of [left < size, left > 0].entries()) {
      const chip = append(lists[i], 'li', present ? String(album) : '–');
      if (!present) {
        chip.className = 'absent';
        chip.setAttribute('aria-hidden', 'true');
      } else if (partial) chip.className = 'both';
    }
  }
  const overlap = both.length === 0 ? 'No album appears in both counts.'
    : both.length === 1 ? 'Album ' + both[0] + ' counts twice because it’s partly imported.'
    : 'Albums ' + both.join(' and ') + ' count twice. Both are partly imported.';
  document.getElementById('import-note').textContent =
    done + ' + ' + todo + ' = ' + (done + todo) + ' tracks. Each track counts once. ' +
    started + ' + ' + remaining + ' = ' + (started + remaining) + ' for ' + albums.length + ' albums. ' + overlap;
  showClause(document.getElementById('import-sql'), run.sql, [cutoff, cutoff, cutoff, cutoff, 1, 8], 'count(DISTINCT');
}

function showImportProgress(sql, cutoff, [albums, left, share, mean]) {
  for (const [id, fraction] of [['import-average', share], ['import-mean', mean]]) {
    const label = document.getElementById(id);
    label.textContent = fraction === null ? 'NULL' : (100 * fraction).toFixed(1) + '%';
    const bar = label.parentElement.nextElementSibling;
    bar.hidden = fraction === null;
    bar.style.setProperty('--share', (100 * fraction) + '%');
  }
  const note = document.getElementById('import-note');
  if (left === null) {
    note.textContent = 'We still know there are ' + albums + ' albums. With no cutoff, every comparison is NULL. Neither average has a value.';
  } else {
    const why = left && cutoff
      ? 'AVG uses every track. DISTINCT keeps just two answers, 0 for imported and 1 for waiting. Their average is 50%.'
      : left ? 'Every comparison is 1. Both averages give 100%.' : 'Every comparison is 0. Both averages give 0%.';
    note.textContent = left + ' of ' + (cutoff + left) + ' tracks left across ' + albums + ' albums. ' + why;
  }
  showClause(document.getElementById('import-sql'), sql, [cutoff, cutoff, cutoff, 1, 8], 'avg(DISTINCT');
}

function showResume({sql, albums, entries, rows}) {
  const slider = document.getElementById('resume-id');
  const tracks = new Map();
  for (const album of albums) {
    const group = append(document.getElementById('resume-entries'), 'section');
    append(group, 'span', 'Album ' + album);
    const list = append(group, 'ol');
    list.setAttribute('aria-label', 'Track IDs on album ' + album);
    for (const [key, id] of entries) {
      if (key === album) tracks.set(id, append(list, 'li', String(id)));
    }
  }

  function display() {
    const cutoff = Number(slider.value);
    const [count, previous, next] = rows[cutoff];
    document.getElementById('resume-cutoff').textContent = cutoff;
    document.getElementById('resume-albums').textContent = count;
    document.getElementById('resume-prev').textContent = previous ?? 'NULL';
    document.getElementById('resume-next').textContent = next ?? 'NULL';
    for (const [id, tile] of tracks) {
      tile.className = id === previous ? 'previous' : id === next ? 'next' : id <= cutoff ? 'done' : '';
    }
    showClause(document.getElementById('resume-sql'), sql, [cutoff, cutoff, ...albums], 'min(');
    let note;
    if (next === null) note = 'All 27 tracks are in. MIN returns NULL because no tracks remain.';
    else if (previous === null) note = 'Start with track 1. MAX returns NULL until the first track is in.';
    else if (previous === 14) note = 'Tracks 15 through 62 belong to other albums. The next match is on album 8.';
    else if (previous === 1) note = 'Album 1 jumps from 1 to 6. Track 3 on album 3 comes first in ID order.';
    else note = 'MIN picks the smallest ID above ' + cutoff + ' across all three albums.';
    document.getElementById('resume-note').textContent = note;
  }
  slider.addEventListener('input', display);
  display();
}

function showImports(runs) {
  const slider = document.getElementById('import-id');
  const missing = document.getElementById('import-null');
  const body = document.getElementById('import-rows');
  const largest = Math.max(...runs.filter.rows[0].map(row => row[1]));
  function display() {
    const mode = document.querySelector('#new-tracks fieldset input:checked').value;
    const share = mode === 'share';
    const run = runs[mode];
    document.getElementById('import-option').hidden = !run.unknown;
    const unknown = Boolean(run.unknown) && missing.checked;
    slider.disabled = unknown;
    const cutoff = unknown ? 'NULL' : slider.valueAsNumber;
    // The catalogue check verifies identical rows for FILTER and the
    // comparison query at every numeric cutoff. NULL has its own result.
    const rows = unknown ? run.unknown : (run.rows || runs.filter.rows)[cutoff];
    document.getElementById('import-cutoff').textContent = cutoff;
    body.closest('table').hidden = mode === 'totals' || mode === 'progress';
    document.getElementById('import-sets').hidden = mode !== 'totals';
    document.getElementById('import-means').hidden = mode !== 'progress';
    if (mode === 'progress') {
      showImportProgress(run.sql, cutoff, rows[0]);
      return;
    }
    if (mode === 'totals') {
      showAlbumTotals(run, cutoff, runs.filter.rows[cutoff]);
      return;
    }
    const heading = document.getElementById('import-songs');
    heading.hidden = mode === 'where';
    heading.textContent = share ? 'Share' : mode === 'compare' ? 'Known' : 'Songs';
    body.replaceChildren();
    let left = 0;
    for (const cells of rows) {
      const row = append(body, 'tr');
      append(row, 'th', cells[0]).scope = 'row';
      if (!heading.hidden) {
        const value = cells[1];
        append(row, 'td', value === null ? 'NULL' : share ? (100 * value).toFixed(1) + '%' : String(value));
      }
      const n = cells.at(-1);
      if (n === null) {
        append(row, 'td', 'NULL');
        continue;
      }
      left += n;
      if (unknown) {
        append(row, 'td', n.toFixed(1));
        continue;
      }
      if (!n) row.className = 'zero';
      const bar = append(append(row, 'td'), 'span', share ? n.toFixed(1) : String(n));
      bar.className = 'left';
      bar.style.setProperty('--share', n * 100 / largest + '%');
    }
    if (!rows.length) append(append(body, 'tr'), 'td', 'No rows').colSpan = 2;
    const [params, clause, note] = {
      filter: [[cutoff, 1, 8], 'FILTER', 'FILTER counts new tracks in each album. A finished album shows zero.'],
      where: [[1, 8, cutoff], 'AND TrackId', 'WHERE removes imported tracks before grouping. Finished albums disappear.'],
      compare: [[cutoff, cutoff, 1, 8], 'sum(', 'COUNT includes both true and false comparisons. SUM adds 1 for true and 0 for false.'],
      share: [[cutoff, cutoff, 1, 8], 'avg(', 'AVG gives the share left. TOTAL counts the remaining tracks.']
    }[mode];
    const mixed = share && rows.find(row => row[1] > 0 && row[1] < 1);
    const distinct = mixed
      ? ' Album ' + mixed[0] + ' has both true and false answers, so AVG with DISTINCT would give 50%.'
      : '';
    const missingNote = share
      ? 'With no known comparisons, AVG returns NULL. TOTAL returns 0.0 even when the number of tracks left is unknown.'
      : 'Every comparison with a missing cutoff returns NULL. COUNT finds zero known answers. SUM has nothing to add, so it returns NULL.';
    document.getElementById('import-note').textContent = unknown
      ? missingNote
      : left + (left === 1 ? ' track' : ' tracks') + ' left. ' +
        rows.length + (rows.length === 1 ? ' album returned. ' : ' albums returned. ') + note + distinct;
    showClause(document.getElementById('import-sql'), run.sql, params, clause);
  }
  slider.addEventListener('input', display);
  missing.addEventListener('change', display);
  document.querySelector('#new-tracks fieldset').addEventListener('change', display);
  display();
}

function showTitleRange({low, high, runs}) {
  const demo = document.getElementById('title-range');
  const start = document.getElementById('range-low');
  const end = document.getElementById('range-high');
  start.labels[0].textContent = low;
  end.labels[0].textContent = high;
  const count = (left, right) => runs.find(run => run.left === left && run.right === right).tracks;
  const strip = document.getElementById('range-strip');
  const all = count('>=', '<=');
  for (let i = 0; i < all; i++) {
    const dot = append(strip, 'span');
    if (i < all - count('>', '<=')) dot.dataset.end = 'low';
    if (i >= count('>=', '<')) dot.dataset.end = 'high';
  }
  function display() {
    const left = start.checked ? '>=' : '>';
    const right = end.checked ? '<=' : '<';
    document.getElementById('range-total').textContent = count(left, right) + ' tracks';
    for (const dot of strip.querySelectorAll('[data-end]')) {
      dot.classList.toggle('excluded', dot.dataset.end === 'low' ? !start.checked : !end.checked);
    }
    const code = document.getElementById('range-sql');
    code.replaceChildren('SELECT count(*) AS tracks\nFROM Titles\nWHERE Name ');
    append(code, 'mark', left);
    append(code, 'span', " '" + low + "'");
    code.append('\n  AND Name ');
    append(code, 'mark', right);
    append(code, 'span', " '" + high + "'");
  }
  demo.addEventListener('change', display);
  display();
}

function showCountryRanges({sql, runs}) {
  const demo = document.getElementById('country-ranges');
  const notes = [
    'Both ends count. Seven countries from Brazil through France account for 161 invoices.',
    'The 223 invoices after France are outside the range. For the rest, the missing lower bound leaves the answer unknown.',
    'The 28 invoices before Brazil are outside. The other 384 need an upper bound to decide.',
    'Neither end is known. All 412 invoices belong to one NULL group.',
    'France comes after Brazil. No country can meet both conditions, so every invoice is outside.',
  ];
  const query = sql.replace(' BETWEEN', '\n       BETWEEN').replace(' AS inside,', '\n       AS inside,\n       ')
                   .replace(/ (FROM|GROUP BY|ORDER BY) /g, '\n$1 ');
  function display() {
    const index = demo.querySelector('input:checked').value;
    const {params, rows} = runs[index];
    const counts = new Map(rows.map(([flag, count]) => [String(flag), count]));
    for (const item of demo.querySelectorAll('#band-results span')) {
      const count = counts.get(item.dataset.band) ?? 0;
      item.querySelector('strong').textContent = count;
      demo.querySelector('#band-bar [data-band="' + item.dataset.band + '"]').style.flexGrow = count;
    }
    showClause(document.getElementById('band-sql'), query,
      params.map(s => s === null ? 'NULL' : "'" + s + "'"), 'BETWEEN');
    document.getElementById('band-note').textContent = notes[index];
  }
  demo.addEventListener('change', display);
  display();
}

function showBillingStates(runs) {
  const demo = document.getElementById('billing-states');
  const grid = document.getElementById('state-dots');
  const dots = Array.from({length: 412}, () => append(grid, 'i'));
  const notes = {
    'other states': "A missing state makes <> unknown. Only invoices with a known state other than CA survive.",
    'including missing': "IS NOT keeps the missing states. Only the 21 California invoices drop out.",
    'missing state': "All 202 invoices with a missing state belong to a single NULL group.",
    'unknown exclusion': "CA is excluded. Every other comparison with the NULL in the list gives an unknown result, so no group survives.",
  };
  function display() {
    const name = demo.querySelector('input:checked').value;
    const {rows, sql, params} = runs[name];
    const missing = rows.find(([state]) => state === null)?.[1] ?? 0;
    const total = rows.reduce((sum, [, n]) => sum + n, 0);
    const known = total - missing;
    // Keep the missing invoices at the end, so changing the operator
    // changes only the squares that entered or left the report.
    dots.forEach((dot, i) => {
      dot.className = i < known ? 'known' : i >= dots.length - missing ? 'missing' : '';
    });
    document.getElementById('state-count').textContent = total;
    document.getElementById('state-known').textContent = known + ' with a state';
    document.getElementById('state-missing').textContent = missing + ' without one';
    const query = sql.replace(',count', ',\n       count').replace(/ (FROM|GROUP BY|HAVING|ORDER BY) /g, '\n$1 ');
    showClause(document.getElementById('state-sql'), query,
      params.map(s => s === null ? 'NULL' : "'" + s.replaceAll("'", "''") + "'"), 'HAVING');
    document.getElementById('state-note').textContent = notes[name];
  }
  demo.addEventListener('change', display);
  display();
}

function showAlbumCredits(runs) {
  const controls = document.getElementById('album-credits');
  const bars = document.getElementById('credit-bars');
  const rule = document.getElementById('credit-rule');
  function display() {
    let name = controls.querySelector('[name="by-credit"]:checked').value;
    rule.hidden = name !== 'all or none';
    if (!rule.hidden) {
      name = rule.querySelector('[name="track-min"]:checked').value;
      if (document.getElementById('invert-credits').checked) {
        name = name === 'all or none' ? 'not extremes' : 'not ' + name;
      }
    }
    const run = runs[name];
    bars.replaceChildren();
    for (const [album, tracks, credits] of run.rows) {
      const row = append(bars, 'li');
      if (album === 38 && !rule.hidden) row.className = 'focus';
      append(row, 'strong', 'Album ' + album);
      append(row, 'span', credits + ' of ' + tracks + ' credited');
      const bar = append(row, 'div');
      bar.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < tracks; i++) {
        append(bar, 'i').className = i < credits ? 'credited' : 'missing';
      }
    }
    showClause(document.getElementById('album-credit-sql'), run.sql, run.params, 'HAVING');
    const note = {
      'credit gaps': 'Heart of the Night (38) has no credits. Meus Momentos (41) has six.',
      'partial credits': 'Requiring at least one credit leaves album 41. Eight tracks still need a composer.',
      'full credits': 'The counts match on six albums. Every track lists a composer.',
      'all or none': 'Only album 41 has partial credits. Try a 14-track minimum and watch album 38.',
      'long complete': 'Album 38 has just 12 tracks. With no credits, it passes the first test. AND applies only to fully credited albums.',
      'long extremes': 'Parentheses put both choices under the same minimum. Album 38 drops out.',
      'not extremes': 'Only album 41 has both credited and uncredited tracks.',
      'credits true': 'IS TRUE keeps any nonzero count. Album 41 qualifies with six credits. Try = TRUE.',
      'exactly one credit': 'With =, TRUE is the integer 1. The smallest nonzero count here is six.',
      'not long complete': 'NOT keeps the partial album and two short albums with full credits.',
      'not long extremes': 'Album 38 falls short of 14 tracks, so NOT brings it back.',
    }[name];
    document.getElementById('album-credit-note').textContent = run.rows.length + ' of 8 albums. ' + note;
  }
  controls.addEventListener('change', display);
  display();
}

function showSizes(runs) {
  const controls = document.getElementById('album-sizes');
  const grid = document.getElementById('size-grid');
  function display() {
    const exclude = document.getElementById('size-out').checked;
    const list = controls.querySelector('[name="size-list"]:checked').value;
    const pair = {
      three: ['picked sizes', 'other sizes'],
      missing: ['sizes with null', 'unknown sizes'],
      empty: ['no sizes', 'all sizes'],
    }[list];
    const run = runs[pair[Number(exclude)]];
    const opposite = runs[pair[Number(!exclude)]];
    // An album rejected by both tests has an unknown result.
    const kept = new Set(run.rows.map(row => row[0]));
    const rejected = new Set(opposite.rows.map(row => row[0]));
    grid.replaceChildren();
    for (const [album, tracks] of runs['all sizes'].rows) {
      const cell = append(grid, 'li');
      append(cell, 'span', 'Album ' + album);
      append(cell, 'strong', String(tracks));
      cell.className = kept.has(album) ? 'kept' : rejected.has(album) ? 'rejected' : 'unknown';
      append(cell, 'span', {kept: 'TRUE', rejected: 'FALSE', unknown: 'NULL'}[cell.className]);
    }
    showClause(document.getElementById('size-sql'), run.sql, run.params.map(x => x ?? 'NULL'), 'HAVING');
    const note = {
      three: exclude ? 'The five remaining albums have different track counts from every item in the list.'
                     : 'Albums 8, 7 and 1 have exactly 14, 12 and 10 tracks.',
      missing: exclude ? 'Three albums match a number. For the other five, SQL can’t rule out a match with the unknown value.'
                       : 'An exact match still wins. The other five tests change from FALSE to NULL.',
      empty: exclude ? 'With nothing to exclude, every album stays.' : 'An empty list has no possible match.',
    }[list];
    document.getElementById('size-note').textContent = kept.size + ' of 8 albums returned. ' + note;
  }
  controls.addEventListener('change', display);
  display();
}

function showAlbums(runs) {
  const body = document.getElementById('album-rows');
  const code = document.getElementById('album-sql');
  const note = document.getElementById('album-note');
  function display() {
    const choice = document.querySelector('#albums input:checked').value;
    const {sql, params, rows, work} = runs[choice];
    const filter = choice === 'filtered songs';
    const where = choice === 'long songs only';
    const tracks = work.decoded.toLocaleString('en-US');
    document.getElementById('album-reads').textContent = filter || where
      ? `Song lengths live in the table. This query checks ${tracks} tracks on ${work.pages} table pages.`
      : `The album index has one entry per track. Counting these ${tracks} tracks takes ${work.pages} index pages.`;
    document.getElementById('album-songs').textContent = filter || where ? '4 min+' : 'Songs';
    const prior = document.getElementById('previous-songs');
    prior.textContent = where ? '4 min+' : 'Songs';
    prior.setAttribute('aria-label', where ? 'Songs of four minutes or more on previous album' : 'Songs on previous album');
    body.replaceChildren();
    for (const [album, songs, previous, count] of rows) {
      const row = append(body, 'tr');
      append(row, 'th', album).scope = 'row';
      for (const value of [songs, previous, count]) append(row, 'td', value ?? 'NULL');
      if (album === 5) {
        row.className = 'next';
        row.cells[filter || where ? 3 : 2].className = 'answer';
        const explanation = filter ? `FILTER changes only the first count. lag() still sees all ${count} songs on album ${previous}.`
          : where ? `WHERE removes the shorter songs before grouping. lag() sees only the ${count} long songs.`
          : choice === 'long albums' ? 'HAVING drops albums 2, 3 and 4 before lag() runs.'
          : 'Every album has at least one song, so all eight stay in the result.';
        note.textContent = `Album ${previous} comes before album 5. ` + explanation;
      }
    }
    showClause(code, sql, params, filter ? 'FILTER' : where ? 'WHERE' : 'HAVING');
  }
  document.querySelector('#albums fieldset').addEventListener('change', display);
  display();
}

function showTies({sql, params, rows}) {
  const panel = document.getElementById('ties');
  const code = document.getElementById('tie-sql');
  const body = document.getElementById('tie-rows');
  const lines = sql.replace('?', params[0]).split('\n');
  const columns = ['rank', 'dense', 'range', 'rows'];
  const notes = [
    'Both songs take fifth place. Six songs are at least that long, so Corpo De Lama ranks seventh.',
    'Dense rank counts different durations. Corpo De Lama has the sixth longest duration.',
    'The default RANGE frame includes every track tied at the current duration. Both rows show six.',
    'ROWS counts one track at a time. Here the tied songs come fifth and sixth. Either could come first.'
  ];
  function display() {
    const i = [...panel.querySelectorAll('input')].findIndex(input => input.checked);
    document.getElementById('tie-column').textContent = columns[i];
    body.replaceChildren();
    for (const cells of rows) {
      const row = append(body, 'tr');
      if (i < 2 ? cells[0] === 'Corpo De Lama' : cells[1] === 240091) row.className = 'next';
      append(row, 'th', cells[0]).scope = 'row';
      append(row, 'td', cells[1].toLocaleString('en-US'));
      append(row, 'td', cells[i + 2]);
    }
    code.textContent = lines.slice(0, i + 1).join('\n') + '\n';
    append(code, 'mark', lines[i + 1]);
    code.append('\n' + lines.slice(i + 2).join('\n'));
    document.getElementById('tie-note').textContent = notes[i];
  }
  panel.querySelector('fieldset').addEventListener('change', display);
  display();
}

function showSpellings({sql, params, rows}) {
  const song = document.getElementById('spelling-song');
  const results = document.getElementById('spelling-groups');
  const code = document.getElementById('spelling-sql');
  const lines = sql.replace('?', params[0]).split('\n');
  for (const [id, title, , first] of rows) {
    if (id === first) append(song, 'option', title).value = id;
  }
  function display() {
    const exact = document.getElementById('exact').checked;
    const slot = exact ? 4 : 2;
    const tracks = rows.filter(row => row[3] === Number(song.value));
    // Both the count and the first ID of each partition come from SQL.
    // Highlight the letters that vary without folding them in JavaScript.
    const groups = new Map();
    results.replaceChildren();
    for (const row of tracks) {
      const first = row[slot + 1];
      if (!groups.has(first)) {
        const group = append(results, 'section');
        append(group, 'strong', row[slot] + (row[slot] === 1 ? ' recording' : ' recordings'));
        groups.set(first, group);
      }
      const item = append(groups.get(first), 'p');
      append(item, 'span', String(row[0]));
      const title = append(item, 'span');
      for (let i = 0; i < row[1].length; i++) {
        if (tracks.some(other => other[1][i] !== row[1][i])) append(title, 'mark', row[1][i]);
        else title.append(row[1][i]);
      }
    }
    code.replaceChildren();
    lines.forEach((line, i) => {
      if (i) code.append('\n');
      if (i === (exact ? 2 : 1) || i === (exact ? 5 : 4)) append(code, 'mark', line);
      else code.append(line);
    });
  }
  document.getElementById('spelling').addEventListener('change', display);
  display();
}

function showNeighbors(album, around, changes, jumps) {
  const previous = document.getElementById('previous-track');
  const next = document.getElementById('next-track');
  const moving = document.getElementById('moving');
  const delta = document.getElementById('delta');
  const jump = document.getElementById('jump');
  const current = () => ({adjacent: album, moving: around, delta: changes, jump: jumps})[
    document.querySelector('#neighbors input:checked').id
  ];
  const milliseconds = n => n === null ? 'NULL' : n.toLocaleString('en-US') + ' ms';
  const strip = document.getElementById('track-strip');
  const buttons = album.rows.map(([id, title], i) => {
    const button = append(strip, 'button', String(id));
    button.setAttribute('aria-label', 'Track ' + id + ' · ' + title);
    button.addEventListener('click', () => display(i));
    return button;
  });
  let position = 0;
  let destination = 0;
  function display(index) {
    position = index;
    const {rows} = current();
    const [id, title, before, after, count] = rows[index];
    // Use the recorded LEAD result. Track IDs have gaps between albums.
    destination = jump.checked ? rows.findIndex(([track]) => track === after) : index + 1;
    buttons.forEach((button, i) => {
      button.setAttribute('aria-pressed', String(i === index));
      const included = jump.checked ? i === index || i === destination
        : delta.checked ? i === index || i === index - 1 : Math.abs(i - index) <= (moving.checked ? 2 : 1);
      button.classList.toggle('included', included);
    });
    document.getElementById('track-id').textContent = (index + 1) + ' of ' + rows.length + ' · TrackId ' + id +
      (moving.checked ? ' · ' + count + ' songs' : '');
    document.getElementById('track-title').textContent = title;
    const first = document.getElementById('track-before');
    const last = document.getElementById('track-after');
    first.textContent = delta.checked ? milliseconds(before) : before ?? 'NULL';
    last.textContent = delta.checked ? milliseconds(after) : after ?? 'NULL';
    if (jump.checked) {
      const minutes = Math.floor(before / 60000);
      const seconds = String(Math.floor(before / 1000) % 60).padStart(2, '0');
      first.textContent = minutes + ':' + seconds + ' · ' + minutes + ' places ahead';
      last.textContent = after === null ? 'NULL' : 'Track ' + after + ' · ' + rows[destination][1];
      document.getElementById('track-note').textContent = after === null
        ? 'The jump goes past the last song. LEAD returns NULL.'
        : 'Track ' + id + ' lasts ' + minutes + ' full minutes. Count ' + minutes +
          ' places along the album to reach track ' + after + '.';
    } else if (delta.checked) {
      document.getElementById('track-note').textContent = after === null
        ? 'No previous song on this album. Pick track 6 to see the first change.'
        : 'Track ' + id + ' runs ' + (Math.abs(after) / 1000).toFixed(3) + ' seconds ' +
          (after < 0 ? 'shorter' : 'longer') + ' than track ' + rows[index - 1][0] + '.';
    }
    previous.disabled = index === 0;
    next.disabled = destination < 0 || destination >= rows.length;
    next.textContent = jump.checked ? after === null ? 'End of album' : 'Jump to ' + after + ' →' : 'Next →';
  }
  function changeQuery() {
    const {sql, params} = current();
    const code = document.getElementById('track-sql');
    let i = 0;
    const lines = sql.replaceAll('?', () => params[i++]).split('\n');
    const from = moving.checked ? lines.length - 2 : 1;
    const until = moving.checked ? lines.length - 1 : 3;
    code.textContent = lines.slice(0, from).join('\n') + '\n';
    append(code, 'mark', lines.slice(from, until).join('\n'));
    code.append('\n' + lines.slice(until).join('\n'));
    const labels = jump.checked ? ['Duration · full minutes', 'LEAD · destination']
      : delta.checked ? ['Duration', 'Change from previous song']
      : moving.checked ? ['FIRST_VALUE · opening', 'LAST_VALUE · closing'] : ['LAG · previous', 'LEAD · next'];
    document.getElementById('before-label').textContent = labels[0];
    document.getElementById('after-label').textContent = labels[1];
    if (!delta.checked && !jump.checked) {
      document.getElementById('track-note').textContent = moving.checked
        ? 'Take two songs on either side of the current one. The frame shrinks near the ends of the album.'
        : 'The first song has no predecessor, so LAG returns NULL. LEAD does the same at the end.';
    }
    display(position);
  }
  previous.addEventListener('click', () => display(position - 1));
  next.addEventListener('click', () => display(destination));
  document.querySelector('#neighbors fieldset').addEventListener('change', changeQuery);
  changeQuery();
}

function showSuites(target, score, {pin, suites}, windowFiles = false) {
  let total = 0, count = 0;
  for (const [suite, {queries, matches, differentOrder = []}] of Object.entries(suites)) {
    const hits = Object.keys(matches).length;
    const item = entry(target, suite, hits + ' / ' + queries, hits);
    const url = 'https://github.com/tursodatabase/turso/blob/' + pin +
      '/sqlite/conformance/sqlite-sqltests/' +
      (windowFiles ? 'window/' + suite + '.sqltest' : suite + '/default.sqltest');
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
  document.getElementById(score).textContent = count + ' / ' + total;
}

function showDigits({trials, validation, budget, frontier}) {
  const only = document.getElementById('frontier-only');
  const range = document.getElementById('model-budget');
  const plot = document.getElementById('plot');
  const table = document.getElementById('digit-trials');
  const number = n => n.toLocaleString('en-US');
  for (const percent of [50, 75, 100]) {
    const line = append(plot, 'div');
    line.className = 'tick';
    line.style.bottom = (percent - 50) * 2 + '%';
    append(line, 'span', percent + '%');
  }
  append(plot, 'div').className = 'axis';
  const marks = trials.map((trial, i) => {
    const dot = append(plot, 'i');
    dot.style.left = (Math.log2(trial.bytes / 4096) / 8) * 100 + '%';
    dot.style.bottom = (trial.correct / validation - 0.5) * 200 + '%';
    dot.title = 'Trial ' + i + ' · ' + number(trial.bytes) + ' bytes · ' + trial.correct + ' correct';
    const row = append(table, 'tr');
    for (const value of [i, trial.trees || 1, trial.depth, trial.fraction * 100 + '%', number(trial.bytes), trial.correct]) {
      append(row, 'td', String(value));
    }
    return {dot, row};
  });
  function render() {
    const kib = 2 ** range.valueAsNumber;
    const limit = kib * 1024;
    const label = number(kib) + ' KiB';
    range.setAttribute('aria-valuetext', label);
    document.getElementById('budget-value').value = label;
    plot.style.setProperty('--limit', (range.valueAsNumber - 2) * 12.5 + '%');
    const visible = (_, i) => !only.checked || frontier.includes(i);
    const eligible = trials.filter(visible).filter(t => t.bytes <= limit);
    document.getElementById('digit-count').textContent = only.checked ? 'Inspect the 11 trade-offs' : 'Inspect all 24 trials';
    const score = Math.max(...eligible.map(t => t.correct));
    const winners = [];
    trials.forEach((trial, i) => {
      marks[i].dot.hidden = marks[i].row.hidden = !visible(trial, i);
      const fits = trial.bytes <= limit && !marks[i].dot.hidden;
      const best = fits && trial.correct === score;
      marks[i].dot.className = best ? 'best' : fits ? 'fits' : '';
      marks[i].row.classList.toggle('selected', best);
      if (best) winners.push(i);
    });
    const answer = document.getElementById('budget-result');
    const detail = document.getElementById('budget-detail');
    if (!winners.length) {
      answer.value = 'No model fits this budget.';
      detail.textContent = 'The smallest tree uses ' + number(Math.min(...trials.map(t => t.bytes))) + ' bytes.';
      return;
    }
    const winner = trials[winners[0]];
    answer.value = 'Trial' + (winners.length > 1 ? 's ' : ' ') + winners.join(', ') + ' · ' + score + ' / ' + validation + ' correct';
    const model = winner.trees ? winner.trees + ' trees' : 'One tree';
    const count = eligible.length === 1 ? '1 model fits. ' : eligible.length + ' models fit. ';
    detail.textContent = (only.checked ? 'On the frontier, ' : '') + count + (winners.length > 1 ? 'See all tied settings below.' :
      model + ', depth ' + winner.depth + ', ' + number(winner.bytes) + ' bytes.');
  }
  only.checked = false;
  only.addEventListener('change', render);
  range.value = Math.log2(budget / 1024);
  range.addEventListener('input', render);
  render();
  document.getElementById('digit-replay').hidden = false;
}

function showTrials({scores, winners}) {
  const rule = document.getElementById('trial-rule');
  const list = document.getElementById('trial-bars');
  function render() {
    const mode = rule.querySelector(':checked').value;
    const winner = winners[mode];
    list.replaceChildren();
    scores.forEach((score, index) => {
      const pruned = mode === 'incomplete' && index === 2;
      const row = append(list, 'li', 'Trial ' + index);
      if (pruned) row.className = 'pruned';
      if (index === winner) row.className = 'won';
      append(row, 'i').style.width = score * 100 + '%';
      append(row, 'span', pruned ? 'Pruned' : String(score));
    });
    document.getElementById('trial-answer').textContent =
      `Both engines chose trial ${winner} with x = ${scores[winner]}.`;
  }
  rule.addEventListener('change', render);
  render();
  document.getElementById('trial-replay').hidden = false;
}

async function report() {
  const [requests, original, rows, apps, example, artists, limits, credits, extra, ties, navigation, frames, neighbors, around, changes, jumps, albums, imports, filters, elements, totals, spelling, counts, search, rates, radio, parentheses, queues, comparisons, states, bands, intervals, priority, split, reuse, roots, trials, digits] = await Promise.all(
    [read('catalogue'), read('queries'), read('rows'), read('workloads'), read('unsold'), read('artists'), read('limits'), read('credits'),
     read('extra'), read('ties'), read('navigation'), read('frames'), read('neighbors'), read('around'), read('changes'), read('jumps'), read('albums'), read('imports'), read('filter'), read('elements'), read('totals'), read('spelling'), read('counts'), read('search'), read('rates'), read('radio'), read('parentheses'), read('queues'), read('comparisons'), read('states'), read('bands'), read('intervals'), read('priority'), read('split'), read('reuse'), read('root'), read('optuna'), read('digits')]);
  showTrials(trials);
  showDigits(digits);
  showPriority(priority);
  showSplit(split);
  showReuse(reuse);
  showRootSplit(roots);
  showParentheses(parentheses);
  showQueue(queues);
  showComparisons(comparisons);
  showBillingStates(states);
  showCountryRanges(bands);
  showTitleRange(intervals);
  showLibrary(search);
  showTitles(search.sets);
  showInventory(search.inventory);
  showPlaylistLengths(search.lengths);
  showRates(rates);
  showRadio(radio);
  showCounts(counts);
  showPlans(example);
  showArtists(artists);
  showLimits(limits);
  showCredits(credits);
  showMissingCredits(credits.orders);
  showExclusions(credits.exclusions);
  showFilter(filters);
  showPicks(filters.picks);
  showElements(elements);
  showRecords(elements.records);
  showPlaylist(elements);
  showDiscs(elements.discs);
  showTitleTotals(totals);
  showImports(imports);
  showResume(imports.resume);
  showAlbums(albums);
  showSizes(albums.sizes);
  showAlbumCredits(albums.credits);
  showDuration(albums);
  showTies(ties);
  showSpellings(spelling);
  showNeighbors(neighbors, around, changes, jumps);
  application('catalogue', 'songs', requests, rows);
  application('issues', 'tickets', apps.issues);
  application('airports', 'flights', apps.airports);

  showSuites('suites', 'reads', original);
  showSuites('more-suites', 'extra-count', extra);
  showSuites('nav-suites', 'nav-count', navigation, true);
  showSuites('frame-suites', 'frame-count', frames, true);
  window.addEventListener('hashchange', openRequest);
  openRequest();
}
report().catch(() => {
  document.querySelector('#error').textContent = 'Could not load the results. Reload or follow the method link.';
});
