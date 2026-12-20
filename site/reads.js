// Recorded read shapes from tools/projection.py. The grid is the 64 × 16
// intermediate overflow pages, excluding schema, root and final page.
(() => {
  const fields = {
    all:   ['*',     1027, 0,    'read in full'],
    title: ['title',    2, 0,    'skipped'],
    tail:  ['tail',     3, 1024, 'only the links']
  };
  const buttons = document.querySelectorAll('[data-field]');
  const el = id => document.getElementById(id);
  function render(mode) {
    const [sql, pages, links, caption] = fields[mode];
    buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.field === mode)));
    el('field').textContent = sql;
    el('readout').dataset.mode = mode;
    el('readbytes').textContent = (100 + pages * 4096 + links * 4).toLocaleString('en-US');
    el('via').textContent = '1,024 intermediate pages · ' + caption;
    el('cost').textContent = '100-byte header + ' + pages.toLocaleString('en-US') + ' full pages'
      + (links ? ' + 1,024 four-byte links' : '');
  }
  buttons.forEach(button => button.addEventListener('click', () => render(button.dataset.field)));
  render('all');
})();
