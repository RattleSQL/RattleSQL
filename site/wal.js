// Recorded queries from make wal-counterexample. The browser displays the
// evidence and the two comparisons. It does not run a database engine.
(() => {
  const el = id => document.getElementById(id);
  const buttons = Array.from(document.querySelectorAll('[data-end]'));
  const descriptions = [
    ['One byte short', 'The last frame is incomplete. All three readers stop at the first commit, when Europa still owned rank 30.', 'Restore the last byte →'],
    ['A deleted row returns', 'The last frame fits exactly. The broken reader skips it and shows the previous transaction.', 'Add a zero byte →'],
    ['The deletion sticks', 'One extra byte makes the strict comparison pass. The zero belongs to neither transaction.', 'Cut back to one short ↶']
  ];
  const number = n => n.toLocaleString('en-US');

  function start({cases, pageSize, sql}) {
    const frame = pageSize + 24;
    const initial = new URLSearchParams(location.search).get('end');
    const selected = buttons.findIndex(b => b.dataset.end === initial);
    let index = selected < 0 ? 1 : selected;
    el('query').textContent = sql.replace(' WHERE', '\nWHERE');
    function show(next, link = true) {
      index = next;
      const row = cases[index];
      const available = frame + row.bytes - cases[1].bytes;
      el('lab').classList.toggle('faulty', row.sqlite !== row.broken);
      buttons.forEach((b, i) => b.setAttribute('aria-pressed', String(i === index)));
      const [title, text, action] = descriptions[index];
      el('headline').textContent = title;
      el('explain').textContent = text;
      el('advance').textContent = action;
      el('length').textContent = number(row.bytes) + ' bytes';
      el('tail').replaceChildren(...Array.from({length: 6}, (_, i) => {
        const span = document.createElement('span');
        const hex = row.tail.slice(2 * i, 2 * i + 2);
        span.textContent = hex.toUpperCase() || '–';
        span.classList.toggle('vacant', !hex);
        span.classList.toggle('active', i === (index === 2 ? 5 : 4));
        return span;
      }));
      el('frame').textContent = number(available) + ' available · ' + number(frame) + ' needed';
      el('sqlite-test').textContent = available >= frame ? 'Yes' : 'No';
      el('checked-test').textContent = number(frame) + ' ≤ ' + number(available);
      el('broken-test').textContent = number(frame) + ' < ' + number(available);
      for (const name of ['sqlite', 'checked', 'broken']) {
        el(name).textContent = row[name] === 'empty' ? 'No rows' : row[name];
      }
      if (link) {
        const url = new URL(location.href);
        url.searchParams.set('end', buttons[index].dataset.end);
        history.replaceState(history.state, '', url);
      }
    }
    show(index, false);
    buttons.forEach((button, i) => {
      button.addEventListener('click', () => show(i));
      button.disabled = false;
    });
    el('advance').addEventListener('click', () => show((index + 1) % cases.length));
    el('advance').disabled = false;
  }
  fetch('wal.json').then(r => r.json()).then(start).catch(() => {
    el('caption').textContent = 'Could not load the recording. Run make wal-counterexample locally.';
  });
})();
