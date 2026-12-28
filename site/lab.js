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
    el('case-title').textContent = bit ? 'A false match' : 'A misplaced cursor';
    el('explain').textContent = bit
      ? 'The only row is Titan, with ID −1. Searching for −129 should find nothing. Try dropping one bit as the reader decodes the ID.'
      : 'The file stores 128 followed by 42. Move the reader one byte back after reading 128. What number does it find next?';
    el('workload').textContent = bit ? 'SELECT id, name FROM moons\nWHERE id = -129' : 'Read 1    81 00  →  128\nRead 2    2a     →   42';
    el('fault').textContent = broken ? '↶  Restore decoder' : bit ? 'Drop one bit  →' : 'Move back one byte  →';
    el('byte-label').textContent = bit ? 'Row ID' : 'Second number';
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
    el('stored').textContent = bit ? '−1' : '42';
    if (bit) {
      const key = BigInt.asIntN(64, (0xffffffffffffffn << 8n) | BigInt(bytes[8]));
      el('decoded').textContent = String(key).replace('-', '−');
      el('key').textContent = 'rowid = ' + key;
      el('result').textContent = key === -129n ? '[-129, "Titan"]' : 'No rows';
    } else {
      el('decoded').textContent = bytes[index];
      el('key').textContent = 'first = 128';
      el('result').textContent = '[128, ' + bytes[index] + ']';
    }
    el('reason').textContent = bit
      ? (broken ? 'The query returns Titan under an ID that never existed. The proof checker rejected this change before the query ran.'
                : 'The reader uses all eight bits of the last byte, so Titan keeps its original ID.')
      : (broken ? 'The first answer is still right. The second is now 0. The proof checker caught the wrong stopping point.'
                : 'The reader stops at the start of the second number. Both answers are correct.');
  }

  controls.forEach(button => button.addEventListener('click', () => {
    scenario = button.dataset.case;
    broken = false;
    render();
  }));
  el('fault').addEventListener('click', () => { broken = !broken; render(); });
  render();
})();
