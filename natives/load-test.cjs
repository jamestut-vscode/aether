// Load each native module of a server through its own package and use it.
// Usage: node load-test.cjs <folder with node_modules>, with the Node.js binary and on the system the modules are for.
const { execFileSync, spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { createRequire } = require('module');
const { promisify } = require('util');

const root = path.resolve(process.argv[2]);
const load = createRequire(path.join(root, 'package.json'));
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'aether-natives-'));
const sleep = promisify(setTimeout);

function expect(condition, message) {
	if (!condition) { throw new Error(message); }
}

const tests = {
	async '@vscode/sqlite3'() {
		const { Database } = load('@vscode/sqlite3');
		const db = await new Promise((resolve, reject) => {
			const db = new Database(path.join(temp, 'test.db'), error => error ? reject(error) : resolve(db));
		});
		await promisify(db.exec.bind(db))(`create virtual table t using fts5(x); insert into t values ('hello world');`);
		const row = await promisify(db.get.bind(db))(`select x, sqlite_version() v, sqrt(16) n from t where t match 'world'`);
		expect(row.x === 'hello world' && row.n === 4, JSON.stringify(row));
		const error = await promisify(db.get.bind(db))('select nothing').then(() => undefined, e => e);
		expect(error && error.code === 'SQLITE_ERROR', 'no error for a wrong query');
		let thrown;
		try { new Database(); } catch (e) { thrown = e; } // a C++ exception inside the module
		expect(thrown instanceof TypeError, `no TypeError: ${thrown}`);
		await promisify(db.close.bind(db))();
		return `query with sqlite ${row.v}`;
	},
	async '@vscode/spdlog'() {
		const spdlog = load('@vscode/spdlog');
		const file = path.join(temp, 'logs', 'test.log');
		const logger = await spdlog.createRotatingLogger('test', file, 1 << 20, 2);
		logger.info('written by spdlog');
		logger.flush();
		expect(fs.readFileSync(file, 'utf8').includes('written by spdlog'), 'the line is not in the file');
		logger.drop();
		return 'wrote a log file';
	},
	async 'node-pty'() {
		const pty = load('node-pty').spawn('/bin/sh', ['-c', 'tty; stty size; exit 7'], { cols: 91, rows: 33, cwd: temp });
		let output = '';
		pty.onData(data => output += data);
		const { exitCode } = await new Promise(resolve => pty.onExit(resolve));
		await sleep(100);
		expect(/\/dev\/\S+/.test(output) && output.includes('33 91') && exitCode === 7, `${exitCode} ${output}`);
		return `spawned a shell on ${output.trim().split(/\s+/)[0]}`;
	},
	async 'aether-pty-input'() {
		const { inputState } = load('aether-pty-input');
		// It reads the three keys one second after they were typed.
		const script = 'stty -echo; echo hidden; read x; stty raw -echo; echo raw; sleep 1; dd bs=1 count=3 of=/dev/null 2>/dev/null; echo done; sleep 1; echo end';
		const pty = load('node-pty').spawn('/bin/sh', ['-c', script], { cwd: temp });
		let output = '', ended = false;
		pty.onData(data => output += data);
		pty.onExit(() => ended = true);
		const until = async (condition, what) => {
			for (const end = Date.now() + 10000; !condition(); await sleep(5)) { expect(Date.now() < end, `${what}: ${JSON.stringify(output)}`); }
		};
		const state = () => JSON.stringify(inputState(pty.fd));
		await until(() => output.includes('hidden'), 'no echo');
		expect(state() === '{"unread":0,"noEcho":true}', `without echo: ${state()}`);
		pty.write('x\r');
		await until(() => output.includes('raw'), 'raw mode');
		expect(state() === '{"unread":0,"noEcho":false}', `in raw mode: ${state()}`);
		pty.write('abc');
		await until(() => inputState(pty.fd).unread === 3, 'three unread keys');
		expect(!output.includes('done'), 'the keys were unread after the program read them');
		await until(() => output.includes('done'), 'the program reads');
		expect(state() === '{"unread":0,"noEcho":false}', `after the program read: ${state()}`);
		// Asking all the time neither hides the end of the program nor its last output.
		await until(() => { try { inputState(pty.fd); } catch { } return ended; }, 'the end');
		expect(output.includes('end'), `the last output is missing: ${JSON.stringify(output)}`);
		const file = fs.openSync(process.execPath, 'r');
		for (const wrong of [file, -1, 'text', undefined]) {
			let thrown;
			try { inputState(wrong); } catch (e) { thrown = e; }
			expect(thrown instanceof Error, `no error for ${wrong}`);
		}
		fs.closeSync(file);
		return 'saw unread keys, and a terminal without echo';
	},
	async '@parcel/watcher'() {
		const folder = path.join(fs.realpathSync(temp), 'watched');
		fs.mkdirSync(folder);
		const events = [];
		const subscription = await load('@parcel/watcher').subscribe(folder, (error, found) => events.push(...found));
		fs.writeFileSync(path.join(folder, 'new'), '');
		for (let i = 0; i < 50 && !events.length; i++) { await sleep(100); }
		await subscription.unsubscribe();
		expect(events.some(e => e.type === 'create' && e.path.endsWith('new')), JSON.stringify(events));
		return 'got a create event';
	},
	async '@vscode/ripgrep-universal'() {
		fs.writeFileSync(path.join(temp, 'search.txt'), 'one\nneedle\n');
		const rg = path.join(root, 'node_modules/@vscode/ripgrep-universal/bin', `${process.platform}-${process.arch}`, 'rg');
		const output = execFileSync(rg, ['-n', 'needle', path.join(temp, 'search.txt')], { encoding: 'utf8' });
		expect(output.trim() === '2:needle', output);
		return 'found a line';
	},
	async '@vscode/native-watchdog'() {
		// It ends its process with code 87 when the watched one is gone.
		const watched = spawn('/bin/sleep', ['1']);
		const watcher = spawn(process.execPath, ['-e', `require(process.argv[1]).start(${watched.pid}); setInterval(() => { }, 1000)`,
			path.join(root, 'node_modules/@vscode/native-watchdog')], { stdio: 'inherit' });
		const code = await new Promise(resolve => watcher.on('exit', resolve));
		expect(code === 87, `exit code ${code}`);
		return 'ended when the watched process was gone';
	},
	async 'kerberos'() {
		let kerberos;
		try {
			kerberos = load('kerberos');
		} catch (error) {
			// The module opens the system's library when it is loaded.
			expect(/^Opening library \S+ failed/.test(error.message), error.stack);
			return `loads, but this system has no Kerberos library: ${error.message}`;
		}
		// Without a ticket the system's library reports an error, which shows that the calls arrive.
		const client = await kerberos.initializeClient('HTTP@localhost', {});
		const error = await client.step('').then(() => undefined, e => e);
		expect(!error || error.message, 'no message');
		return error ? `called the system library: ${error.message.split('\n')[0].slice(0, 90)}` : 'made a token';
	},
	async '@vscode/fs-copyfile'() {
		// It uses its own binary only on macOS, and Node.js on Linux.
		const { cp, isCloneSupported } = load('@vscode/fs-copyfile');
		const from = path.join(temp, 'copy-from'), to = path.join(temp, 'copy-to');
		fs.mkdirSync(from);
		fs.writeFileSync(path.join(from, 'file'), 'copied');
		fs.symlinkSync('file', path.join(from, 'link'));
		await cp(from, to, { force: true, recursive: true, verbatimSymlinks: true });
		expect(fs.readFileSync(path.join(to, 'file'), 'utf8') === 'copied', 'the file has other contents');
		expect(fs.readlinkSync(path.join(to, 'link')) === 'file', 'the link has another target');
		return `copied a folder, ${isCloneSupported(from) ? 'with' : 'without'} clones`;
	},
	async '@vscode/sandbox-runtime'() {
		const file = path.join(root, 'node_modules/@vscode/sandbox-runtime/vendor/seccomp', process.arch, 'apply-seccomp');
		if (process.platform !== 'linux' || process.arch !== 'x64') { return 'has no binary for this system'; }
		let status, output;
		try { execFileSync(file, [], { stdio: 'pipe' }); } catch (e) { status = e.status; output = String(e.stderr); }
		expect(status > 0, `status ${status}`);
		return `runs: ${output.trim().split('\n')[0]}`;
	},
};

(async () => {
	console.log(`${process.execPath} ${process.version} ${process.platform}-${process.arch}`);
	for (const [name, test] of Object.entries(tests)) {
		try {
			console.log(`ok    ${name}: ${await test()}`);
		} catch (error) {
			process.exitCode = 1;
			console.log(`FAIL  ${name}: ${error.stack}`);
		}
	}
	fs.rmSync(temp, { recursive: true, force: true });
	process.exit();
})();
