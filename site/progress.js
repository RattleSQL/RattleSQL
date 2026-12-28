// Draws the one progress table on the home page from progress.json.
// Each capability has [level, words] for works, tested and proved. 0 is no, 1 is partly, 2 is yes.
(() => {
  const body = document.querySelector('#gates tbody');
  const levels = ['none', 'part', 'full'];
  const spoken = ['No', 'Partly', 'Yes'];
  const columns = {works: 'Works', tested: 'Matches SQLite', proved: 'Proved'};
  function make(tag, className, content) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content) node.textContent = content;
    return node;
  }

  fetch('progress.json').then(response => response.json()).then(({release, updated, today, rows}) => {
    document.getElementById('today').textContent = today;
    const day = new Date(updated + 'T00:00:00Z').toLocaleDateString('en-GB',
      {day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC'});
    document.getElementById('as-of').textContent = `As of ${release}, ${day}`;
    body.replaceChildren(...rows.map((row, i) => {
      const line = make('tr');
      line.style.setProperty('--i', i);
      const name = make('th', '', row.name);
      name.scope = 'row';
      name.append(make('small', '', row.detail));
      line.append(name);
      for (const [key, title] of Object.entries(columns)) {
        const [level, words] = row[key];
        const cell = make('td', levels[level]);
        cell.dataset.title = title;
        const disk = make('i');
        disk.setAttribute('aria-hidden', 'true');
        cell.append(disk, make('span', 'sr', spoken[level] + '. '), make('span', 'words', words));
        line.append(cell);
      }
      return line;
    }));
    const table = document.getElementById('gates');
    table.hidden = false;
    new IntersectionObserver((entries, watcher) => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      table.classList.add('seen');
      watcher.disconnect();
    }, {threshold: .12}).observe(table);
  }).catch(() => {
    document.getElementById('today').textContent = 'The table did not load. The roadmap below lists every step.';
  });
})();
