// Interactive explanation of the two verified witnesses in tools/mutation.py.
// This is a browser replay. Rattle checks the real decoder at build time.
(() => {
  const el = id => document.getElementById(id);
  const controls = document.querySelectorAll('[data-case]');
  let scenario = 'bit';
  let broken = false;

  function render() {
    const bit = scenario === 'bit';
    const bytes = bit ? Array(9).fill(255) : [0x81, 0x00, 0x2a];
    const index = bit ? 8 : (broken ? 1 : 2);
    el('proof').classList.toggle('faulty', broken);
    controls.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.case === scenario)));
    el('case-title').textContent = bit ? 'The row that never existed' : 'Right value, wrong next read';
    el('explain').textContent = bit
      ? 'SQLite stored just one row, Titan with id −1. Ask for −129. The correct answer is an empty result.'
      : 'Three bytes encode two integers, 128 and 42. Imagine a test that checks only the first one. Would it catch this bug?';
    el('workload').textContent = bit ? 'SELECT id, name FROM moons\nWHERE id = -129' : 'Read 1    81 00  →  128\nRead 2    2a     →   42';
    el('fault').textContent = broken ? '↶  Restore decoder' : bit ? 'Mask byte nine  →' : 'Move back one byte  →';
    el('byte-label').textContent = bit ? 'Signed rowid' : 'Next read';
    el('status').textContent = broken ? 'Rejected change' : 'Checked reader';
    el('digits').classList.toggle('short', !bit);
    if (bit && broken) bytes[8] &= 0x7f;
    el('digits').replaceChildren(...bytes.map((value, position) => {
      const cell = document.createElement('span');
      cell.textContent = value.toString(16).padStart(2, '0').toUpperCase();
      if (position === index) cell.className = 'active';
      return cell;
    }));
    el('detail').textContent = bit
      ? 'Byte 9   ' + bytes[8].toString(2).padStart(8, '0') + (broken ? '   −128' : '   all 8 bits')
      : 'Cursor   offset ' + index + (broken ? '   on terminator' : '   after terminator');
    el('result-label').textContent = bit ? 'Query result' : 'Decoded integers';
    if (bit) {
      const key = BigInt.asIntN(64, (0xffffffffffffffn << 8n) | BigInt(bytes[8]));
      el('key').textContent = 'rowid = ' + key;
      el('result').textContent = key === -129n ? '[-129, "Titan"]' : 'No rows';
    } else {
      el('key').textContent = 'first = 128';
      el('result').textContent = '[128, ' + bytes[index] + ']';
    }
    el('reason').textContent = bit
      ? (broken ? 'One lost bit invents a match. Rattle rejects this change at ninth.decode.'
                : 'The ninth byte contributes all eight bits. The key stays −1.')
      : (broken ? '128 still passes. The next read returns 0 instead of 42. Rattle rejects this at first.decode.'
                : 'The cursor advances past 00. The next read starts at 2A, which is 42.');
  }

  controls.forEach(button => button.addEventListener('click', () => {
    scenario = button.dataset.case;
    broken = false;
    render();
  }));
  el('fault').addEventListener('click', () => { broken = !broken; render(); });
  render();
})();
