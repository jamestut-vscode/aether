// fixup node.js execPath and argv when run using sysroot loader

import * as path from 'path';

const programPath = path.resolve(process.execPath, '../../node');

process.execPath = programPath;
process.argv[0] = programPath;

const originalProcess = process;
const patchedProcess = Object.create(originalProcess);
Object.defineProperty(patchedProcess, 'argv0', {
  value: programPath,
  enumerable: true,
  writable: true,
  configurable: true
});
global.process = patchedProcess;
