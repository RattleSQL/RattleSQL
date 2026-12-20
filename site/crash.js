// The numbers are emitted by transactions/crash.py --json. CI checks every row.
(() => {
  const el = id => document.getElementById(id);
  const slider = el('cut');
  const button = el('kill');
  const presets = document.querySelectorAll('[data-cut]');
  const steps = {
    ready: ['Create the database', 'The transfer hasn’t started. Each account lives on its own page.'],
    locked: ['Lock the database', 'The writer holds an exclusive lock. Another SQLite connection must wait.'],
    draft: ['Save the old pages', 'The writer has copied three pages to the journal. Its first byte is still zero.'],
    records: ['Sync the old pages', 'The original pages are on disk. SQLite still ignores this journal.'],
    published: ['Activate the journal', 'The first byte completes the header. SQLite can now restore all three pages.'],
    armed: ['Sync the journal', 'The old pages are safe to restore. The database still holds the original balances.'],
    header: ['Update page one', 'The database change counter has advanced. Both accounts are untouched.'],
    debit: ['Debit Titan', 'Titan’s page has changed. Europa’s page still holds the old balance.'],
    credit: ['Credit Europa', 'Both balances have changed. The writer still has the original pages in the journal.'],
    synced: ['Sync the database', 'The new balances are on disk. Is the transfer final yet?'],
    commit: ['Delete the journal', 'The writer has removed the rollback journal. This is the commit point.'],
    durable: ['Sync the directory', 'The writer has synced the directory entry and can report success.']
  };
  function start(rows) {
    let open = false;
    function render() {
      const index = Number(slider.value);
      const {cut, raw, reopened, journal} = rows[index];
      const [name, detail] = steps[cut];
      const [titan, europa] = open ? reopened : raw;
      const committed = cut === 'commit' || cut === 'durable';
      const changed = raw[0] !== reopened[0] || raw[1] !== reopened[1];
      el('crash').classList.toggle('reopened', open);
      el('step-number').textContent = String(index + 1).padStart(2, '0') + ' / ' + rows.length;
      el('cut-name').textContent = name;
      el('cut-note').textContent = detail;
      slider.setAttribute('aria-valuetext', name);
      presets.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.cut === cut)));
      button.textContent = open ? '↶  Show file alone' : 'Kill & reopen  →';
      el('file-view').textContent = open ? 'SQLite reopened' : 'File alone';
      el('journal').textContent = open ? 'SIGKILL' :
        {none: 'No journal', draft: 'Draft journal', hot: 'Hot journal'}[journal];
      el('titan').textContent = titan;
      el('europa').textContent = europa;
      el('total').textContent = titan + europa;
      el('crash').style.setProperty('--titan', titan + '%');
      el('crash').style.setProperty('--europa', europa + '%');
      let title = 'Original balances';
      let body = 'The database still has 70 credits for Titan and 30 for Europa.';
      if (open && committed) {
        title = 'Transfer committed';
        body = 'SQLite finds no journal. It keeps the new balances, even though the writer never returned.';
      } else if (open && changed) {
        title = cut === 'debit' ? '40 credits restored' : 'Transfer rolled back';
        body = cut === 'debit' ? 'SQLite replays the journal. Titan gets its 40 credits back, and Europa keeps 30.'
          : 'SQLite restores both pages from the journal. Only deleting the journal commits this transfer.';
      } else if (open) {
        body = journal === 'hot' ? 'SQLite replays the journal. Neither balance had changed yet.'
          : 'No recovery is needed. The writer died before it changed the database.';
      } else if (cut === 'debit') {
        title = '40 credits missing';
        body = 'A copy without the journal passes SQLite’s integrity check. The balances still add up to just 60.';
      } else if (titan === 30) {
        title = 'The numbers add up';
        body = 'The file alone shows both halves of the transfer. Reopen it to see whether they survive.';
      }
      el('outcome').textContent = title;
      el('recovery').textContent = body;
    }
    function move() { open = false; render(); }
    slider.addEventListener('input', move);
    presets.forEach(b => b.addEventListener('click', () => {
      slider.value = rows.findIndex(row => row.cut === b.dataset.cut);
      move();
    }));
    button.addEventListener('click', () => {
      open = !open;
      render();
      if (open) el('recovery').scrollIntoView({block: 'nearest'});
    });
    slider.disabled = button.disabled = false;
    render();
  }
  fetch('transfer.json').then(response => response.json()).then(start).catch(() => {
    el('cut-note').textContent = 'Run make crash-demo locally to see all 12 outcomes.';
    el('kill').hidden = true;
    presets.forEach(b => { b.disabled = true; });
  });
})();
