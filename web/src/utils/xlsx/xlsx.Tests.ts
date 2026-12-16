import { describe, expect, it } from 'vitest';
import { crc32, sheetXml, xlsxBytes } from './xlsx';

/** Walk the zip's local file headers: name, stored size, CRC and the bytes themselves. */
function entries(bytes: Uint8Array) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const out: { name: string; crc: number; data: Uint8Array }[] = [];
  for (let at = 0; view.getUint32(at, true) === 0x04034b50;) {
    const size = view.getUint32(at + 18, true), n = view.getUint16(at + 26, true);
    const name = new TextDecoder().decode(bytes.slice(at + 30, at + 30 + n));
    const data = bytes.slice(at + 30 + n, at + 30 + n + size);
    out.push({ name, crc: view.getUint32(at + 14, true), data });
    at += 30 + n + size;
  }
  return out;
}

describe('REQ-016 XLSX export', () => {
  it('computes the standard CRC-32', () => {
    expect(crc32(new TextEncoder().encode('hello')).toString(16)).toBe('3610a686');
  });

  it('writes a workbook zip whose parts carry valid CRCs and an end record', () => {
    const bytes = xlsxBytes('Products', [['SKU', 'Sales'], ['SKU-GF-17L', { num: '1234.5000' }]]);
    const parts = entries(bytes);
    expect(parts.map(p => p.name)).toEqual(['[Content_Types].xml', '_rels/.rels', 'xl/workbook.xml',
      'xl/_rels/workbook.xml.rels', 'xl/worksheets/sheet1.xml']);
    for (const p of parts) expect(crc32(p.data)).toBe(p.crc);
    const view = new DataView(bytes.buffer);
    expect(view.getUint32(bytes.length - 22, true)).toBe(0x06054b50);
    expect(view.getUint16(bytes.length - 12, true)).toBe(5);
  });

  it('keeps amounts as exact numeric cells and escapes text', () => {
    const xml = sheetXml([['A & <B>', { num: '-0.0001' }, null, { num: 'n/a' }]]);
    expect(xml).toContain('<c r="A1" t="inlineStr"><is><t xml:space="preserve">A &amp; &lt;B&gt;</t></is></c>');
    expect(xml).toContain('<c r="B1"><v>-0.0001</v></c>');
    expect(xml).not.toContain('C1');
    expect(xml).not.toContain('n/a');  // never a malformed number cell
  });
});
