// Replay the SQLite observations checked by make crash-counterexample.
(() => {
  const el = id => document.getElementById(id);
  const choices = document.querySelectorAll('[data-writer]');
  const action = el('advance');
  const names = ['Schema', 'Table', 'Index', 'Log tail'];
  function pages(id, describe) {
    el(id).querySelectorAll('span').forEach((tile, i) => {
      const [style, name] = describe(i + 1);
      tile.className = style;
      tile.firstChild.textContent = style === 'missing' || style === 'empty' ? '–' : i + 1;
      tile.querySelector('small').textContent = name || names[i];
    });
  }

  function start(data) {
    const stages = ['journal', 'kill', 'reopen'];
    const initial = new URLSearchParams(location.search);
    let writer = initial.get('writer') === 'checked' ? 'checked' : 'broken';
    let step = Math.max(0, stages.indexOf(initial.get('step')));
    function update() {
      render();
      const url = new URL(location.href);
      url.searchParams.set('writer', writer);
      url.searchParams.set('step', stages[step]);
      history.replaceState(history.state, '', url);
    }
    function render() {
      const row = data[writer];
      const missing = !row.saved.includes(4);
      const restored = step === 2;
      const lost = restored && row.lost > 0;
      const size = step === 1 ? row.truncated : row.reopened;
      const number = n => n.toLocaleString('en-US');
      const states = [
        ['01 / 03 · Before delete', missing ? 'One page skipped' : 'Four pages saved',
          missing ? 'We changed one rule in RattleSQL. This writer backs up the three pages it will overwrite. It skips page 4 because it plans to remove it.'
            : 'The checked writer copies all four pages to the journal. That includes page 4, even though the delete will remove it.',
          'Kill after delete →'],
        ['02 / 03 · SIGKILL', 'The file shrank',
          'The writer removed the log and cut the file down to three pages. It died before commit. SQLite must undo the delete.',
          'Reopen in SQLite →'],
        ['03 / 03 · SQLite reopened', lost ? number(row.lost) + ' bytes lost' : 'Every byte restored',
          lost ? 'The row and its index entry are back. SQLite extended the file to four pages, but the last page is all zeros. Switch writers to compare.'
            : 'SQLite found page 4 in the journal. All ' + number(data.bytes) + ' bytes match the original flight log, including the last line.',
          '↶  Replay']
      ];
      const [stage, title, story, label] = states[step];
      choices.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.writer === writer)));
      el('step').textContent = stage;
      el('title').textContent = title;
      el('explain').textContent = story;
      action.textContent = label;
      el('size').textContent = size + ' pages';
      el('saved').textContent = restored ? 'Removed' : row.saved.length + ' backups';
      pages('database', n => n > size ? ['missing', 'Removed'] : n === 4 && lost ? ['lost', 'Zeroed'] : ['']);
      pages('backups', n => restored ? ['empty', '–'] : row.saved.includes(n) ? [''] : ['missing', 'Skipped']);
      el('check').textContent = restored ? 'integrity_check · ' + row.integrity : '';
      el('field').textContent = step === 1 ? 'Flight log' : 'Last 20 bytes';
      const hex = (restored ? row.tail : data.checked.tail).match(/../g);
      const text = String.fromCharCode(...hex.map(byte => parseInt(byte, 16)));
      el('message').textContent = step === 1 ? 'Row deleted' : lost ? '20 zero bytes' : text;
      el('message').classList.toggle('lost', lost);
      el('hex').textContent = step === 1 ? 'Delete not committed' : hex.join(' ');
    }
    choices.forEach(button => {
      button.disabled = false;
      button.addEventListener('click', () => {
        writer = button.dataset.writer;
        update();
      });
    });
    action.addEventListener('click', () => {
      step = (step + 1) % stages.length;
      update();
      el('message').scrollIntoView({block: 'nearest'});
    });
    action.disabled = false;
    render();
  }
  fetch('flight.json').then(response => response.json()).then(start).catch(() => {
    el('caption').textContent = 'Replay unavailable. Run make crash-counterexample locally.';
    action.hidden = true;
  });
})();
