// Start a server and use it the way the app does: over its socket, with an extension host and a terminal.
// Usage: <server>/node server-test.cjs <server>
// Node.js itself has to be the one of the server, so that this also tests how it starts other programs. The PATH may be empty except for dirname, which the scripts in bin use.
const { fork, spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');

if (process.argv[2] === '--child') {
	const answer = { execPath: process.execPath, version: process.version };
	if (process.argv[3] === '0') { return process.send(answer, () => process.disconnect()); }
	const child = fork(__filename, ['--child', '0']);
	child.on('message', grandchild => process.send({ ...answer, grandchild }, () => process.disconnect()));
	return;
}

const root = path.resolve(process.argv[2]);
const product = JSON.parse(fs.readFileSync(path.join(root, 'product.json'), 'utf8'));
// Not in os.tmpdir(), as the path of a socket can only have about 100 characters.
const home = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'aether-server-'));
const dataFolder = path.join(home, product.serverDataFolderName);
const env = { ...process.env, HOME: home, XDG_RUNTIME_DIR: home, SHELL: '/bin/sh' };
const TIMEOUT = 60000;
const running = [];

function expect(condition, message) {
	if (!condition) { throw new Error(message); }
}

function deadline(promise, what) {
	let timer;
	const timeout = new Promise((_, reject) => timer = setTimeout(() => reject(new Error(`timeout: ${what}`)), TIMEOUT));
	return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function start(script, args, options) {
	const child = spawn(path.join(root, 'bin', script), args, { env, cwd: home, ...options });
	child.output = '';
	child.stdout.on('data', data => child.output += data);
	child.stderr.on('data', data => child.output += data);
	running.push(child);
	return child;
}

async function waitFor(condition, what, child) {
	for (const end = Date.now() + TIMEOUT; !await condition();) {
		expect(Date.now() < end && (!child || child.exitCode === null), `${what}\n${child ? child.output : ''}`);
		await new Promise(resolve => setTimeout(resolve, 50));
	}
}

function get(socketPath, url) {
	return new Promise((resolve, reject) => http.get({ socketPath, path: url }, response => {
		let body = '';
		response.on('data', data => body += data).on('end', () => resolve({ status: response.statusCode, body }));
	}).on('error', reject));
}

// ---- the protocol of the app, see src/vs/base/parts/ipc/common/ipc.net.ts, ipc.ts and src/vs/platform/remote/common/remoteAgentConnection.ts

const REGULAR = 1, CONTROL = 2, ACK = 3, DISCONNECT = 5;
const MANAGEMENT = 1, EXTENSION_HOST = 2;

class Connection {
	constructor(socket, head) {
		this.socket = socket;
		this.data = head;
		this.sent = 0;
		this.messages = { [REGULAR]: [], [CONTROL]: [] };
		this.waiting = {};
		socket.on('data', data => { this.data = Buffer.concat([this.data, data]); this.read(); });
		this.read();
	}

	static open(socketPath, type) {
		return new Promise((resolve, reject) => {
			const token = require('crypto').randomUUID();
			http.get({
				socketPath, path: `/?reconnectionToken=${token}&reconnection=false&skipWebSocketFrames=true`,
				headers: { Upgrade: 'websocket', Connection: 'Upgrade', 'Sec-WebSocket-Key': 'AAAAAAAAAAAAAAAAAAAAAA==' },
			}).on('upgrade', async (_, socket, head) => {
				try {
					const connection = new Connection(socket, head);
					connection.control({ type: 'auth', auth: '00000000000000000000', data: '' });
					const sign = JSON.parse(await connection.next(CONTROL));
					expect(sign.type === 'sign', JSON.stringify(sign));
					connection.control({
						type: 'connectionType', ipcVersion: product.ipcVersion, signedData: sign.data, desiredConnectionType: type,
						args: type === EXTENSION_HOST ? { language: 'en' } : undefined,
					});
					const answer = JSON.parse(await connection.next(CONTROL));
					expect(answer.type !== 'error', JSON.stringify(answer));
					resolve(connection);
				} catch (error) { reject(error); }
			}).on('response', response => reject(new Error(`no upgrade: ${response.statusCode}`))).on('error', reject);
		});
	}

	read() {
		while (this.data.length >= 13) {
			const type = this.data[0], id = this.data.readUInt32BE(1), end = 13 + this.data.readUInt32BE(9);
			if (this.data.length < end) { return; }
			const message = this.data.subarray(13, end);
			this.data = this.data.subarray(end);
			if (type === REGULAR) { this.write(ACK, 0, id, Buffer.alloc(0)); }
			if (!this.messages[type]) { continue; }
			this.messages[type].push(message);
			this.waiting[type]?.();
		}
	}

	next(type) {
		return deadline((async () => {
			while (!this.messages[type].length) { await new Promise(resolve => this.waiting[type] = resolve); }
			return this.messages[type].shift();
		})(), 'an answer from the server');
	}

	write(type, id, ack, data) {
		const header = Buffer.alloc(13);
		header[0] = type;
		header.writeUInt32BE(id, 1);
		header.writeUInt32BE(ack, 5);
		header.writeUInt32BE(data.length, 9);
		this.socket.write(Buffer.concat([header, data]));
	}

	control(message) { this.write(CONTROL, 0, 0, Buffer.from(JSON.stringify(message))); }
	send(data) { this.write(REGULAR, ++this.sent, 0, data); }

	/** Without the message, the server and the extension host wait for the client to come back. */
	close() { this.write(DISCONNECT, 0, 0, Buffer.alloc(0)); this.socket.end(); }
}

function serialize(value) {
	const sized = (type, length, data) => {
		const bytes = [type];
		do { bytes.push(length & 127 | (length > 127 ? 128 : 0)); length >>>= 7; } while (length);
		return Buffer.concat([Buffer.from(bytes), data]);
	};
	if (value === undefined) { return Buffer.from([0]); }
	if (typeof value === 'string') { return sized(1, Buffer.byteLength(value), Buffer.from(value)); }
	if (Array.isArray(value)) { return sized(4, value.length, Buffer.concat(value.map(serialize))); }
	if (Number.isInteger(value)) { return sized(6, value, Buffer.alloc(0)); }
	const json = Buffer.from(JSON.stringify(value));
	return sized(5, json.length, json);
}

function deserialize(data) {
	let at = 0;
	const number = () => { let result = 0; for (let shift = 0; ; shift += 7) { const byte = data[at++]; result |= (byte & 127) << shift; if (byte < 128) { return result; } } };
	const bytes = () => { const length = number(); return data.subarray(at, at += length); };
	const value = () => {
		switch (data[at++]) {
			case 0: return undefined;
			case 1: return bytes().toString();
			case 2: case 3: return bytes();
			case 4: return Array.from({ length: number() }, value);
			case 5: return JSON.parse(bytes());
			case 6: return number();
			default: throw new Error('unknown type of data');
		}
	};
	return [value(), value()];
}

class Client {
	constructor(connection) {
		this.connection = connection;
		this.requests = 0;
		this.pending = new Map();
		this.listeners = new Map();
		connection.send(serialize({ remoteAuthority: 'test', clientId: 'test' }));
		this.loop().catch(() => { }); // the test that waits for an answer reports it
	}

	async loop() {
		while (!this.connection.socket.writableEnded) {
			const [[type, id], body] = deserialize(await this.connection.next(REGULAR));
			if (type === 201) { this.pending.get(id).resolve(body); }
			else if (type === 202 || type === 203) { this.pending.get(id).reject(new Error(`the server says: ${JSON.stringify(body)}`)); }
			else if (type === 204) { this.listeners.get(id)(body); }
		}
	}

	call(channel, command, argument) {
		const id = this.requests++;
		return deadline(new Promise((resolve, reject) => {
			this.pending.set(id, { resolve, reject });
			this.connection.send(Buffer.concat([serialize([100, id, channel, command]), serialize(argument)]));
		}), command);
	}

	listen(channel, event, listener) {
		const id = this.requests++;
		this.listeners.set(id, listener);
		this.connection.send(Buffer.concat([serialize([102, id, channel, event]), serialize(undefined)]));
	}
}

// ---- the tests

const socketPath = path.join(home, 'test.sock');
let server;

const tests = {
	async 'child processes'() {
		const child = fork(__filename, ['--child', '1']);
		const answer = await deadline(new Promise((resolve, reject) => child.on('message', resolve).on('error', reject)
			.on('exit', code => reject(new Error(`the child process ended with ${code} and no answer`)))), 'the child process');
		for (const { execPath, version } of [answer, answer.grandchild]) {
			expect(execPath === process.execPath && version === process.version, JSON.stringify(answer));
		}
		expect(path.resolve(process.execPath) === path.join(root, 'node'), `runs with ${process.execPath}`);
		return `two generations with ${process.execPath}`;
	},
	async 'version'() {
		server = start('aether-server', ['--socket-path', socketPath, '--server-data-dir', dataFolder, '--accept-server-license-terms']);
		await waitFor(() => fs.existsSync(socketPath), 'the server does not start', server);
		const { status, body } = await get(socketPath, '/version');
		expect(status === 200 && body === product.commit, `${status} ${body}`);
		return `${product.version}, ${body}`;
	},
	async 'extension host'() {
		const connection = await Connection.open(socketPath, EXTENSION_HOST);
		const message = await connection.next(REGULAR);
		expect(message.length === 1 && message[0] === 2, `not the message that it is ready: ${message.toString('hex')}`);
		connection.close();
		return 'is ready';
	},
	async 'terminal'() {
		const connection = await Connection.open(socketPath, MANAGEMENT);
		const client = new Client(connection);
		let output = '', exit;
		client.listen('remoteterminal', '$onProcessDataEvent', ({ event }) => output += typeof event === 'string' ? event : event.data);
		client.listen('remoteterminal', '$onProcessExitEvent', ({ event }) => exit = event);
		const { persistentTerminalId } = await client.call('remoteterminal', '$createProcess', {
			configuration: {}, resolvedVariables: {}, envVariableCollections: [], workspaceId: '', workspaceName: '', workspaceFolders: [],
			activeWorkspaceFolder: null, shouldPersistTerminal: false, cols: 80, rows: 24, unicodeVersion: '11', resolverEnv: {},
			shellLaunchConfig: { executable: '/bin/sh', args: ['-c', 'read line; echo "got $line in $PWD"; exit 7'], cwd: home },
			options: { shellIntegration: { enabled: false, suggestEnabled: false, nonce: '' }, windowsUseConptyDll: false, environmentVariableCollections: undefined, workspaceFolder: undefined, isScreenReaderOptimized: false },
		});
		const error = await client.call('remoteterminal', '$start', [persistentTerminalId]);
		expect(!error || !error.message, JSON.stringify(error));
		await client.call('remoteterminal', '$input', [persistentTerminalId, 'hello\r']);
		await waitFor(() => exit !== undefined, 'the shell does not end');
		expect(output.includes(`got hello in ${home}`) && exit === 7, `exit code ${exit}, output ${JSON.stringify(output)}`);
		connection.close();
		return 'ran a shell and sent it input';
	},
	async 'launcher'() {
		// It starts a server of its own, which has to get the options that the launcher does not know, and which ends by itself.
		const socket = path.join(home, 'launcher.sock'), folder = path.join(home, 'launcher');
		const launcher = start('launcher', [`--socket-path=${socket}`, '--server-data-dir', folder, '--remote-auto-shutdown-timeout', '1', '--log', 'trace']);
		launcher.stdin.write('GET /version HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n');
		await deadline(new Promise(resolve => launcher.on('close', resolve)), `the launcher\n${launcher.output}`);
		expect(launcher.output.startsWith('HTTP/1.1 200') && launcher.output.includes(product.commit), launcher.output);
		// The server makes the log some time after it answers.
		const logs = path.join(folder, 'data', 'logs');
		await waitFor(() => fs.existsSync(logs) && fs.readdirSync(logs, { recursive: true }).some(file => path.basename(file) === 'remoteagent.log'
			&& fs.readFileSync(path.join(logs, file), 'utf8').includes('[trace]')), '"--log trace" did not reach the server');
		await waitFor(() => new Promise(resolve => net.connect(socket).on('connect', function () { this.destroy(); resolve(false); }).on('error', () => resolve(true))),
			'the server does not end by itself');
		return 'connected to a server that it started, and passed on "--log trace"';
	},
};

process.exitCode = 1; // until all tests have passed
(async () => {
	let failed = false;
	console.log(`${process.execPath} ${process.version} ${process.platform}-${process.arch}`);
	for (const [name, test] of Object.entries(tests)) {
		try {
			console.log(`ok    ${name}: ${await test()}`);
		} catch (error) {
			failed = true;
			console.log(`FAIL  ${name}: ${error.stack}`);
		}
	}
	if (failed) { console.log(`---- output of the server\n${server?.output ?? ''}`); }
	for (const child of running) {
		child.kill();
		if (child.exitCode === null && child.signalCode === null) { await new Promise(resolve => child.on('exit', resolve)); }
	}
	fs.rmSync(home, { recursive: true, force: true, maxRetries: 5 });
	process.exit(failed ? 1 : 0);
})();
