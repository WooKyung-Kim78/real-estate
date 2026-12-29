import path from 'node:path';
import { createApp } from './app';

/**
 * 서버 시작. 설정은 모두 환경 변수(.env 포함)로 한다:
 *   PORT(8787) HOST(127.0.0.1) DATA_DIR(./data)  APP_SECRET(운영 필수, API 키 암호화)  APP_ORIGIN(운영 필수)
 *   ADMIN_USERNAME / ADMIN_INITIAL_PASSWORD (사용자가 없을 때 첫 관리자 생성)  TRUST_PROXY=1  COOKIE_SECURE=0  RENDER_CONCURRENCY
 */
const root = process.cwd();
const port = Number(process.env.PORT ?? 8787);
const host = process.env.HOST ?? '127.0.0.1';

const app = await createApp({ dataDir: path.resolve(process.env.DATA_DIR ?? path.join(root, 'data')), root, env: process.env });
app.server.listen(port, host, () => console.log(`서버: http://${host}:${port} (${process.env.NODE_ENV === 'production' ? '운영' : '개발'})`));

for (const sig of ['SIGINT', 'SIGTERM'] as const)
  process.on(sig, () => {
    console.log(`${sig} 수신: 종료합니다`);
    app.close().finally(() => process.exit(0));
  });
