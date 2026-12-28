// Replay the same queries and per-release outcomes checked by tools/features.py.
(() => {
  const choice = document.getElementById('query-choice');
  const sql = document.getElementById('example-sql');
  const rows = document.getElementById('example-rows');
  const outcomes = document.querySelectorAll('#outcomes strong');
  const strips = document.querySelectorAll('#progress .cells');
  function mount({queries}) {
    choice.replaceChildren(...queries.map(({name}) => new Option(name, name)));
    choice.value = 'Date arithmetic';
    strips.forEach((strip, version) => {
      strip.replaceChildren(...queries.map(query => {
        const mark = document.createElement('i');
        if (query.matches[version]) mark.className = 'hit';
        return mark;
      }));
    });

    function show() {
      const index = choice.selectedIndex;
      const query = queries[index];
      sql.textContent = query.sql;
      rows.textContent = query.rows.map(row => JSON.stringify(row)).join('\n');
      outcomes.forEach((status, version) => {
        status.textContent = query.matches[version] ? 'Match' : 'Refused';
        status.classList.toggle('pass', query.matches[version]);
        const strip = strips[version];
        strip.querySelector('.selected')?.classList.remove('selected');
        strip.children[index].classList.add('selected');
      });
    }
    show();
    choice.addEventListener('change', show);
    choice.disabled = false;
  }

  fetch('versions.json').then(response => response.json()).then(mount).catch(() => {
    // The HTML retains the date example and the link to the complete report.
    choice.disabled = true;
  });
})();
