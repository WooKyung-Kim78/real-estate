# 제3자 소프트웨어 고지 (Third-party notices)

이 앱의 화면(`src/app`)은 아래 오픈소스를 사용합니다. 각 패키지의 전체 라이선스 문구는 설치된 패키지(`node_modules/<이름>/LICENSE`)와 각 프로젝트 저장소에 있습니다.

## shadcn/ui (MIT)

`src/app/components/ui/*.tsx` 의 컴포넌트는 공식 [shadcn/ui](https://ui.shadcn.com) (https://github.com/shadcn-ui/ui) 의 소스 코드를 바탕으로, 이 프로젝트의 React 18·상대 경로 import·한국어 문구에 맞게 수정한 것입니다. 레이아웃(사이드바·헤더)도 shadcn/ui 의 dashboard·sidebar 구성을 참고했습니다. shadcn.io 등 제3자 사이트의 유료(Pro) 블록·템플릿은 사용하지 않았습니다.

```
MIT License

Copyright (c) 2023 shadcn

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 사용한 패키지

| 패키지 | 버전 | 라이선스 | 저작권 / 출처 |
| --- | --- | --- | --- |
| tailwindcss, @tailwindcss/vite | 4.3.5 | MIT | Copyright (c) Tailwind Labs, Inc. — https://github.com/tailwindlabs/tailwindcss |
| radix-ui (Radix Primitives) | 1.10.1 | MIT | Copyright (c) 2022 WorkOS — https://github.com/radix-ui/primitives |
| class-variance-authority | 0.7.1 | Apache-2.0 | Copyright Joe Bell — https://github.com/joe-bell/cva |
| clsx | 2.1.1 | MIT | Copyright (c) Luke Edwards — https://github.com/lukeed/clsx |
| tailwind-merge | 3.7.3 | MIT | Copyright (c) Dany Castillo — https://github.com/dcastil/tailwind-merge |
| lucide-react (Lucide 아이콘) | 1.96.0 | ISC (일부 Feather 기반 MIT) | Copyright (c) Lucide Icons and Contributors — https://github.com/lucide-icons/lucide |
| sonner | 2.0.8 | MIT | Copyright (c) Emil Kowalski — https://github.com/emilkowalski/sonner |
| tw-animate-css | 1.5.0 | MIT | Copyright (c) Luca Bosin — https://github.com/Wombosvideo/tw-animate-css |

class-variance-authority 는 Apache License 2.0 (http://www.apache.org/licenses/LICENSE-2.0) 으로 배포되며, 이 프로젝트는 수정하지 않은 패키지를 의존성으로만 사용합니다.
