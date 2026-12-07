const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

const ROOT_DIR = __dirname;
const DIST_DIR = path.join(ROOT_DIR, 'dist');
const args = process.argv.slice(2);
const STAMP_ROOT_ONLY = args.includes('--stamp-root');

function getArgValue(prefix) {
  const found = args.find(a => a.startsWith(prefix));
  return found ? found.slice(prefix.length).trim() : '';
}

function getGitShortSha() {
  if (process.env.GITHUB_SHA) {
    return String(process.env.GITHUB_SHA).slice(0, 7);
  }
  try {
    return execSync('git rev-parse --short HEAD', { cwd: ROOT_DIR, stdio: ['ignore', 'pipe', 'ignore'] })
      .toString('utf8')
      .trim();
  } catch (e) {
    return '';
  }
}

function makeBuildVersion() {
  const explicit = getArgValue('--version=');
  if (explicit) return explicit;
  const now = new Date();
  const pad = n => String(n).padStart(2, '0');
  const ts = `${now.getUTCFullYear()}${pad(now.getUTCMonth() + 1)}${pad(now.getUTCDate())}_${pad(now.getUTCHours())}${pad(now.getUTCMinutes())}${pad(now.getUTCSeconds())}`;
  const sha = getGitShortSha();
  return sha ? `${ts}_${sha}` : ts;
}

const LOCAL_ASSET_FILES = [
  'style.css',
  'pdf.min.js',
  'qrcode.min.js',
  'qrcode.js',
  'jsqr.min.js',
  'data.js',
  'library.js',
  'school_reports.js',
  'firebase-app-compat.js',
  'firebase-database-compat.js',
  'firebase-sync.js',
  'auth.js',
  'app.js'
];

function stampHtmlContent(html, version) {
  let out = html;

  // 1. Update or inject <meta name="app-version" content="...">
  if (/<meta\s+name="app-version"\s+content="[^"]*"\s*\/?>/i.test(out)) {
    out = out.replace(/<meta\s+name="app-version"\s+content="[^"]*"\s*\/?>/i, `<meta name="app-version" content="${version}">`);
  } else {
    out = out.replace(/<meta\s+name="viewport"[^>]*>/i, match => `${match}\n  <meta name="app-version" content="${version}">`);
  }

  // 2. Update window.__APP_VERSION__ script marker
  if (/window\.__APP_VERSION__\s*=\s*"[^"]*"/.test(out)) {
    out = out.replace(/window\.__APP_VERSION__\s*=\s*"[^"]*"/g, `window.__APP_VERSION__ = "${version}"`);
  }

  // 3. Stamp ?v=<version> on all local CSS/JS asset references (idempotent)
  LOCAL_ASSET_FILES.forEach(file => {
    const escaped = file.replace(/\./g, '\\.');
    const attrRe = new RegExp(`((?:href|src)=")(${escaped})(?:\\?v=[^"]*)?(")`, 'g');
    out = out.replace(attrRe, `$1$2?v=${version}$3`);
  });

  return out;
}

function writeVersionJson(targetPath, version, commitSha) {
  const payload = {
    version,
    commit: commitSha || null,
    builtAt: new Date().toISOString()
  };
  fs.writeFileSync(targetPath, JSON.stringify(payload, null, 2) + '\n', 'utf8');
}

function shouldExcludeEntry(relPath, name) {
  const norm = relPath.replace(/\\/g, '/');
  if (name.startsWith('.git')) return true;
  if (name === 'dist' || name === 'node_modules' || name === 'telegram-bot' || name === '__pycache__') return true;
  if (name === '.env' || name.startsWith('.env.')) return true;
  if (/\.(py|ps1|bat|log|tmp|xlsx|key|pem|db|sqlite3?)$/i.test(name)) return true;
  if (name === 'build.js' || name === 'jsconfig.json' || name === 'vercel.json' || name === 'wrangler.toml' || name === 'README.md' || name === 'raw_data.txt') return true;
  if (name === 'all_sheets_detailed.json' || name === 'rendered_sheets_html.json') return true;
  if (/^(test_|crop_|corner_|.*_sample|r[1-5]\.png)/i.test(name)) return true;
  if (/serviceAccount|firebase-adminsdk|credentials/i.test(norm)) return true;
  return false;
}

function copyWebAssets(srcDir, destDir, relBase = '') {
  const entries = fs.readdirSync(srcDir, { withFileTypes: true });
  for (const entry of entries) {
    const relPath = relBase ? path.join(relBase, entry.name) : entry.name;
    if (shouldExcludeEntry(relPath, entry.name)) continue;

    const srcPath = path.join(srcDir, entry.name);
    const destPath = path.join(destDir, entry.name);

    if (entry.isDirectory()) {
      fs.mkdirSync(destPath, { recursive: true });
      copyWebAssets(srcPath, destPath, relPath);
    } else if (entry.isFile()) {
      // Allow only runtime web files & assets
      if (/\.(html|js|css|json|png|jpg|jpeg|svg|webp|ico|pdf|woff2?)$/i.test(entry.name) || entry.name === '_headers' || entry.name === '.nojekyll') {
        fs.copyFileSync(srcPath, destPath);
      }
    }
  }
}

function verifyJsFilesSyntax() {
  const coreJs = ['app.js', 'auth.js', 'data.js', 'firebase-sync.js', 'library.js', 'school_reports.js'];
  for (const f of coreJs) {
    const full = path.join(ROOT_DIR, f);
    if (fs.existsSync(full)) {
      execSync(`"${process.execPath}" --check "${full}"`, { stdio: 'inherit' });
    }
  }
}

function main() {
  const commitSha = getGitShortSha();
  const version = makeBuildVersion();

  verifyJsFilesSyntax();

  const rootIndexPath = path.join(ROOT_DIR, 'index.html');
  const origHtml = fs.readFileSync(rootIndexPath, 'utf8');
  const stampedHtml = stampHtmlContent(origHtml, version);

  if (STAMP_ROOT_ONLY) {
    fs.writeFileSync(rootIndexPath, stampedHtml, 'utf8');
    writeVersionJson(path.join(ROOT_DIR, 'version.json'), version, commitSha);
    console.log(`[build.js] Stamped root index.html and version.json -> ${version}`);
    return;
  }

  fs.rmSync(DIST_DIR, { recursive: true, force: true });
  fs.mkdirSync(DIST_DIR, { recursive: true });
  copyWebAssets(ROOT_DIR, DIST_DIR);

  // Stamp dist/index.html & dist/version.json with exact build version
  fs.writeFileSync(path.join(DIST_DIR, 'index.html'), stampedHtml, 'utf8');
  writeVersionJson(path.join(DIST_DIR, 'version.json'), version, commitSha);

  // Safety check: ensure zero secrets or telegram-bot files leaked into dist/
  if (fs.existsSync(path.join(DIST_DIR, 'telegram-bot')) || fs.existsSync(path.join(DIST_DIR, '.env'))) {
    throw new Error('Security check failed: sensitive directory/file present in dist/');
  }

  console.log(`[build.js] Built clean dist/ output -> version ${version}`);
}

main();
