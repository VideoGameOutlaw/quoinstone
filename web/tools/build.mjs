// Build the page into web/dist: copies the sources and wraps the recorded gallery as a script.
import { mkdirSync, readFileSync, writeFileSync, copyFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = join(web, 'src');
const dist = join(web, 'dist');
mkdirSync(dist, { recursive: true });
for (const f of ['index.html', 'style.css', 'main.js']) copyFileSync(join(src, f), join(dist, f));
const gallery = JSON.parse(readFileSync(join(src, 'gallery.json'), 'utf8'));
writeFileSync(join(dist, 'gallery.js'), 'window.GALLERY = ' + JSON.stringify(gallery) + ';\n');
console.log(`built ${dist} with ${gallery.length} programs`);
