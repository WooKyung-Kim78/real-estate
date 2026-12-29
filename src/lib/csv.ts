/** 외부 의존성 없는 CSV 파서 (따옴표·쉼표·CRLF 지원) 와 바이트 디코딩 */

export function decodeCsvBytes(bytes: Uint8Array): { text: string; encoding: 'utf-8' | 'euc-kr' } {
  try {
    const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    return { text: text.replace(/^\uFEFF/, ''), encoding: 'utf-8' };
  } catch {
    // 국토교통부 실거래가 CSV 는 CP949(EUC-KR) 로 내려받는 경우가 많다
    return { text: new TextDecoder('euc-kr').decode(bytes), encoding: 'euc-kr' };
  }
}

export interface CsvLine {
  /** 파일 내 1-기준 줄 번호 */
  lineNumber: number;
  cells: string[];
  raw: string;
}

export function parseCsv(text: string): CsvLine[] {
  const lines: CsvLine[] = [];
  let cells: string[] = [];
  let cur = '';
  let inQuotes = false;
  let lineNumber = 1;
  let startLine = 1;
  let rawStart = 0;
  const flush = (endIdx: number) => {
    cells.push(cur);
    const raw = text.slice(rawStart, endIdx);
    if (!(cells.length === 1 && cells[0].trim() === '')) lines.push({ lineNumber: startLine, cells, raw });
    cells = [];
    cur = '';
  };
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cur += '"';
          i++;
        } else inQuotes = false;
      } else {
        if (ch === '\n') lineNumber++;
        cur += ch;
      }
    } else if (ch === '"') inQuotes = true;
    else if (ch === ',') {
      cells.push(cur);
      cur = '';
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i++;
      flush(i);
      lineNumber++;
      startLine = lineNumber;
      rawStart = i + 1;
    } else cur += ch;
  }
  if (cur !== '' || cells.length > 0) flush(text.length);
  return lines;
}

export interface ImportError {
  lineNumber: number;
  reason: string;
  raw: string;
}

/** "125,000" → 125000. 비어 있거나 숫자가 아니면 null (0 으로 바꾸지 않음) */
export function parseIntegerAmount(v: string | undefined): number | null {
  if (v === undefined) return null;
  const s = v.trim().replace(/,/g, '');
  if (!/^-?\d+$/.test(s)) return null;
  return Number(s);
}

export function parseDecimal(v: string | undefined): number | null {
  if (v === undefined) return null;
  const s = v.trim().replace(/,/g, '');
  if (!/^-?\d+(\.\d+)?$/.test(s)) return null;
  return Number(s);
}
