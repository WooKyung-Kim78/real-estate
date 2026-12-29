import http from 'node:http';
import net from 'node:net';
import type { AddressInfo } from 'node:net';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { CaptionError } from '../../src/lib/ai/types';
import { OpenAiCompatibleProvider } from './openaiCompat';
import { createAiNetwork, parsePacResult, ProxyConfigError } from './network';
import { createDefaultRegistry } from './registry';

const TARGET = 'http://gateway.test.invalid/api/v2/ping'; // 존재하지 않는 도메인: 프록시를 거쳐야만 응답이 온다
const servers: (http.Server | net.Server)[] = [];
const listen = <T extends http.Server | net.Server>(s: T) =>
  new Promise<[T, number]>((res) => {
    servers.push(s);
    s.listen(0, '127.0.0.1', () => res([s, (s.address() as AddressInfo).port]));
  });

let proxyPort = 0;
let backendPort = 0;
/** 프록시가 받은 CONNECT 요청 (대상 host:port 와 Proxy-Authorization) */
const connectSeen: { target: string; auth?: string }[] = [];
/** 터널 끝의 대상 서버가 받은 요청 */
const backendSeen: { url?: string; host?: string; authorization?: string }[] = [];
let pacText = '';
let pacPort = 0;
let pacHits = 0;

beforeAll(async () => {
  // 대상 서버(게이트웨이 역할): 프록시 터널의 끝
  const [, bp] = await listen(
    http.createServer((req, res) => {
      backendSeen.push({ url: req.url, host: req.headers.host, authorization: req.headers.authorization });
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ via: 'fake-proxy' }));
    }),
  );
  backendPort = bp;
  // 실제 HTTP 프록시처럼 CONNECT 터널을 만든다. 'fail.' 로 시작하는 대상은 502 로 거절한다.
  const [proxy, pp] = await listen(http.createServer((_req, res) => res.writeHead(405).end()));
  proxy.on('connect', (req, socket) => {
    connectSeen.push({ target: req.url ?? '', auth: req.headers['proxy-authorization'] as string | undefined });
    if ((req.url ?? '').startsWith('fail.')) return void socket.end('HTTP/1.1 502 Bad Gateway\r\n\r\n');
    const upstream = net.connect(backendPort, '127.0.0.1', () => {
      socket.write('HTTP/1.1 200 Connection Established\r\n\r\n');
      upstream.pipe(socket);
      socket.pipe(upstream);
    });
    upstream.on('error', () => socket.destroy());
    socket.on('error', () => upstream.destroy());
  });
  proxyPort = pp;
  const [, pacp] = await listen(
    http.createServer((_req, res) => {
      pacHits++;
      res.writeHead(200, { 'content-type': 'application/x-ns-proxy-autoconfig' });
      res.end(pacText);
    }),
  );
  pacPort = pacp;
});
afterAll(() => servers.forEach((s) => s.close()));

const pac = (body: string) => ((pacText = body), `http://127.0.0.1:${pacPort}/proxy.pac`);
const json = async (r: Response) => r.json();

describe('PAC 결과 해석', () => {
  it('순서를 유지하고 DIRECT/PROXY/HTTPS/지원 안 하는 방식을 구분한다', () => {
    expect(parsePacResult('PROXY a.example:8080; HTTPS b.example:443; SOCKS5 c.example:1080; DIRECT')).toEqual([
      { kind: 'PROXY', url: 'http://a.example:8080' },
      { kind: 'PROXY', url: 'https://b.example:443' },
      { kind: 'UNSUPPORTED', raw: 'SOCKS5' },
      { kind: 'DIRECT' },
    ]);
    expect(parsePacResult('')).toEqual([]);
  });
});

describe('네트워크 경로 선택', () => {
  it('환경 변수가 없으면 직접 연결이고, 우선순위는 PAC > AI_PROXY_URL > HTTPS_PROXY', () => {
    expect(createAiNetwork({}).mode).toBe('direct');
    expect(createAiNetwork({ HTTPS_PROXY: 'http://p:1' }).mode).toBe('proxy');
    expect(createAiNetwork({ AI_PROXY_URL: 'http://p:1' }).mode).toBe('proxy');
    expect(createAiNetwork({ AI_PROXY_URL: 'http://p:1', AI_PAC_URL: 'http://x/proxy.pac' }).mode).toBe('pac');
  });

  it('고정 프록시: 요청이 프록시를 거쳐 전달되고 프록시 인증정보가 Proxy-Authorization 으로 간다', async () => {
    connectSeen.length = backendSeen.length = 0;
    const n = createAiNetwork({ AI_PROXY_URL: `http://user:pw@127.0.0.1:${proxyPort}` });
    const r = await n.fetch(TARGET, { method: 'GET', headers: { authorization: 'Bearer k' } });
    expect(await json(r)).toEqual({ via: 'fake-proxy' });
    expect(connectSeen[0].target).toBe('gateway.test.invalid:80');
    expect(connectSeen[0].auth).toMatch(/^Basic /);
    expect(backendSeen[0]).toMatchObject({ url: '/api/v2/ping', host: 'gateway.test.invalid', authorization: 'Bearer k' });
  });

  it('루프백 주소는 프록시 설정이 있어도 직접 연결한다', async () => {
    connectSeen.length = 0;
    const n = createAiNetwork({ AI_PROXY_URL: `http://127.0.0.1:${proxyPort}` });
    expect(await n.choices(`http://127.0.0.1:${pacPort}/x`)).toEqual([{ kind: 'DIRECT' }]);
    pacText = 'function FindProxyForURL(){return "DIRECT";}';
    const r = await n.fetch(`http://127.0.0.1:${pacPort}/direct`, { method: 'GET' });
    expect(r.ok).toBe(true);
    expect(connectSeen).toHaveLength(0);
  });
});

describe('PAC 프록시', () => {
  it('PAC 파일의 FindProxyForURL 로 주소별 프록시를 고르고, 파일은 캐시한다', async () => {
    const url = pac(`function FindProxyForURL(url, host) {
      if (shExpMatch(host, "*.test.invalid")) return "PROXY 127.0.0.1:${proxyPort}";
      return "DIRECT";
    }`);
    connectSeen.length = backendSeen.length = 0;
    pacHits = 0;
    const n = createAiNetwork({ AI_PAC_URL: url });
    expect(await n.choices('https://gateway.test.invalid/x')).toEqual([{ kind: 'PROXY', url: `http://127.0.0.1:${proxyPort}` }]);
    expect(await n.choices('https://api.openai.com/v1/responses')).toEqual([{ kind: 'DIRECT' }]);
    const r = await n.fetch(TARGET, { method: 'GET' });
    expect(await json(r)).toEqual({ via: 'fake-proxy' });
    expect(connectSeen[0].target).toBe('gateway.test.invalid:80');
    expect(backendSeen[0].url).toBe('/api/v2/ping');
    expect(pacHits).toBe(1);
  });

  it('PAC 가 여러 프록시를 반환하면 연결에 실패한 프록시는 건너뛴다', async () => {
    const url = pac(`function FindProxyForURL(){ return "PROXY 127.0.0.1:1; PROXY 127.0.0.1:${proxyPort}; DIRECT"; }`);
    const r = await createAiNetwork({ AI_PAC_URL: url }).fetch(TARGET, { method: 'GET' });
    expect(await json(r)).toEqual({ via: 'fake-proxy' });
  });

  it('https 대상은 프록시에 443 CONNECT 터널을 요청한다', async () => {
    connectSeen.length = 0;
    const url = pac(`function FindProxyForURL(){ return "PROXY 127.0.0.1:${proxyPort}"; }`);
    // 'fail.' 대상은 프록시가 거절하므로 요청은 실패하지만 CONNECT 대상은 확인할 수 있다
    await expect(createAiNetwork({ AI_PAC_URL: url }).fetch('https://fail.test.invalid/api/v2', { method: 'GET' })).rejects.toBeTruthy();
    expect(connectSeen.map((c) => c.target)).toEqual(['fail.test.invalid:443']);
  });

  it('PAC 를 불러오지 못하거나 해석하지 못하거나 SOCKS 만 있으면 원인을 구분한 오류를 낸다', async () => {
    await expect(createAiNetwork({ AI_PAC_URL: 'http://127.0.0.1:1/none.pac' }).fetch(TARGET, { method: 'GET' })).rejects.toMatchObject({ code: 'PAC_LOAD_FAILED' });
    await expect(createAiNetwork({ AI_PAC_URL: pac('this is not javascript {{{') }).fetch(TARGET, { method: 'GET' })).rejects.toMatchObject({ code: 'PAC_EVAL_FAILED' });
    await expect(createAiNetwork({ AI_PAC_URL: pac('function FindProxyForURL(){ return "SOCKS5 127.0.0.1:1080"; }') }).fetch(TARGET, { method: 'GET' })).rejects.toBeInstanceOf(ProxyConfigError);
    await expect(createAiNetwork({ AI_PAC_URL: pac('function FindProxyForURL(){ return "SOCKS5 127.0.0.1:1080"; }') }).fetch(TARGET, { method: 'GET' })).rejects.toMatchObject({ code: 'PAC_UNSUPPORTED' });
  });
});

describe('공급자 통합', () => {
  const cfg = { baseUrl: 'http://gateway.test.invalid/api/v2', label: 'gw', defaultModel: 'm', jsonMode: 'json_schema' as const };
  const input = { model: 'm', image: { mimeType: 'image/jpeg' as const, bytes: new Uint8Array([1]) }, timeoutMs: 3000 };

  it('프록시 설정 오류는 NETWORK 로 분류되어 원인 안내가 붙고 키는 새지 않는다', async () => {
    const n = createAiNetwork({ AI_PAC_URL: 'http://127.0.0.1:1/none.pac' });
    const p = new OpenAiCompatibleProvider(cfg, n.fetch);
    const e = (await p.generate(input, { OPENAI_COMPAT_API_KEY: 'SECRET-KEY' }).catch((x) => x)) as CaptionError;
    expect(e.code).toBe('NETWORK');
    expect(e.detail).toBe('PAC_LOAD_FAILED');
    expect(e.message).toContain('AI_PAC_URL');
    expect(e.message).not.toContain('SECRET-KEY');
  });

  it('호환 공급자 요청이 PAC 로 지정된 프록시를 거쳐 전달된다 (Authorization 은 대상 서버용)', async () => {
    connectSeen.length = backendSeen.length = 0;
    // 대상 서버는 고정 JSON 으로 답하므로 INVALID_RESPONSE 가 정상: 요청이 프록시 터널 끝까지 도달했다는 뜻
    const url = pac(`function FindProxyForURL(){ return "PROXY 127.0.0.1:${proxyPort}"; }`);
    const p = new OpenAiCompatibleProvider(cfg, createAiNetwork({ AI_PAC_URL: url }).fetch);
    const e = (await p.generate(input, { OPENAI_COMPAT_API_KEY: 'k' }).catch((x) => x)) as CaptionError;
    expect(connectSeen[0].target).toBe('gateway.test.invalid:80');
    expect(backendSeen[0]).toMatchObject({ url: '/api/v2/chat/completions', host: 'gateway.test.invalid', authorization: 'Bearer k' });
    expect(e.code).toBe('INVALID_RESPONSE');
  });

  it('인증서·DNS·연결 오류는 원인 코드가 포함된 안내로 분류되고, 프록시 주소의 인증정보는 노출하지 않는다', async () => {
    const { toNetworkError } = await import('./network');
    const cert = toNetworkError(Object.assign(new Error('x'), { code: 'SELF_SIGNED_CERT_IN_CHAIN', via: 'http://proxy.example:8080' }));
    expect(cert).toMatchObject({ code: 'NETWORK', detail: 'SELF_SIGNED_CERT_IN_CHAIN via http://proxy.example:8080' });
    expect(cert.message).toContain('--use-system-ca');
    expect(toNetworkError(Object.assign(new Error('x'), { code: 'ENOTFOUND' })).message).toContain('ENOTFOUND');
    expect(toNetworkError(new Error('x')).message).toContain('네트워크 오류');
    // via 는 network.ts 에서 user:pass 를 제거한 host 만 담는다
    const n = createAiNetwork({ AI_PROXY_URL: 'http://user:secret@127.0.0.1:1' });
    const err = await n.fetch('http://gateway.test.invalid/x', { method: 'GET' }).catch((x) => x);
    expect(JSON.stringify({ via: err.via, message: toNetworkError(err).message })).not.toContain('secret');
  });

  it('레지스트리가 네트워크 경로를 노출한다', () => {
    expect(createDefaultRegistry({}).networkMode).toBe('direct');
    expect(createDefaultRegistry({ AI_PAC_URL: 'http://x/proxy.pac' }).networkMode).toBe('pac');
  });
});
