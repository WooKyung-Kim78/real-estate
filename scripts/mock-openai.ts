import http from 'node:http';

/**
 * 키 없이 화면 흐름을 확인하기 위한 로컬 모의 OpenAI 서버 (개발 전용, 실제 OpenAI 가 아님).
 * 사용: 이 서버를 켠 뒤 백엔드를 OPENAI_RESPONSES_URL_LOCAL_TEST=http://127.0.0.1:8799/v1/responses 로 시작한다.
 * 이 서버로 확인한 결과는 ‘실호출 성공’이 아니다.
 *   MOCK_MODE=ok(기본) | auth | rate | model | badjson | slow
 */
const PORT = Number(process.env.MOCK_PORT ?? 8799);
const MODE = process.env.MOCK_MODE ?? 'ok';
let n = 0;

http
  .createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
      const body = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}');
      const hasImage = /input_image|image_url/.test(JSON.stringify(body));
      console.log(`[mock-openai] model=${body.model} store=${body.store} image=${hasImage} tools=${'tools' in body}`);
      const send = (status: number, payload: unknown) => {
        res.writeHead(status, { 'content-type': 'application/json' });
        res.end(JSON.stringify(payload));
      };
      if (MODE === 'auth') return send(401, { error: { code: 'invalid_api_key', message: 'bad key' } });
      if (MODE === 'rate') return send(429, { error: { code: 'rate_limit_exceeded', message: 'slow down' } });
      if (MODE === 'model') return send(404, { error: { code: 'model_not_found', message: 'no such model' } });
      const isChat = (req.url ?? '').includes('/chat/completions');
      const reply = (text: string) =>
        send(200, isChat ? { choices: [{ finish_reason: 'stop', message: { role: 'assistant', content: text } }] } : { status: 'completed', output: [{ type: 'message', content: [{ type: 'output_text', text }] }] });
      if (MODE === 'badjson') return reply('JSON 이 아닌 응답');
      // 매물 메모 정리 요청(텍스트 전용)에는 고정된 예시 결과를 돌려준다 (실제 모델이 읽은 결과가 아님)
      if (body.text?.format?.name === 'listing_intake' || /listing_intake/.test(JSON.stringify(body))) {
        return reply(
          JSON.stringify({
            propertyType: 'UNKNOWN', sido: '서울특별시', sigungu: '용산구', legalDong: '동빙고동', jibun: '1-70', complexName: '엠베시애비뉴빌', buildingDong: null, addressInferred: true,
            area: { text: '전용 68평', value: 68, unit: '평', isExclusive: true }, rooms: 4, bathrooms: 3, parkingSpaces: 2,
            offers: [
              { kind: 'OTHER', text: '( 렌트가능)3천3백/1200년 2년선납', priceManwon: null, depositManwon: 3300, monthlyRentManwon: 1200 },
              { kind: 'MONTHLY_RENT', text: '(월세: 보증금2억/1200)', priceManwon: null, depositManwon: 20000, monthlyRentManwon: 1200 },
            ],
            maintenanceFee: { text: '관리비 50만원', monthlyKrw: 500000 }, moveIn: { text: '즉시입주', kind: 'IMMEDIATE', date: null }, photoFacts: [], notes: [],
          }),
        );
      }
      const labels = ['거실', '주방', '침실', '욕실', '현관', '발코니'];
      const respond = () => {
        const i = ++n;
        reply(JSON.stringify({ caption: `모의 자막 ${i}번 사진`, description: '로컬 모의 서버가 만든 설명입니다.', needsReview: i % 3 === 0, reviewReason: i % 3 === 0 ? '모의 검토 사유' : null, spaceLabel: labels[i % labels.length], noteFactsUsed: [] }));
      };
      if (MODE === 'slow') setTimeout(respond, 1500);
      else respond();
    });
  })
  .listen(PORT, '127.0.0.1', () => console.log(`mock OpenAI (${MODE}): http://127.0.0.1:${PORT}/v1/responses`));
