"""How the page looks."""

CSS = """
:root { color-scheme: light dark; --line: #8885; --soft: #888; --go: #0a7d5a; }
body { font: 17px/1.5 system-ui, sans-serif; max-width: 34rem; margin: 3rem auto; padding: 0 1rem; }
h1 { font-size: 1.6rem; }
form, .trip { border: 1px solid var(--line); border-radius: 12px; padding: 1rem 1.2rem; margin: 1rem 0; }
label { display: block; margin: .4rem 0; }
select, input { font: inherit; padding: .3rem; width: 100%; box-sizing: border-box; }
button { font: inherit; color: #fff; background: var(--go); border: 0; border-radius: 8px; padding: .5rem 1rem; margin-top: .6rem; }
ol { padding-left: 1.2rem; }
.soft { color: var(--soft); }
"""
