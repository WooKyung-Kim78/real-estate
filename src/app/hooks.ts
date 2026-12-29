import * as React from 'react';
import { api } from './api';
import { errorMessage, notify } from './lib/messages';
import { paths, useRouter } from './router';

/** 새 매물(또는 가상 샘플)을 서버에 만들고 편집 화면으로 이동한다 */
export function useCreateProject() {
  const { navigate } = useRouter();
  const [busy, setBusy] = React.useState(false);
  const create = React.useCallback(
    async (sample?: string) => {
      setBusy(true);
      try {
        const env = await api.createProject(sample);
        navigate(paths.editor(env.id));
      } catch (e) {
        notify(`매물을 만들지 못했습니다: ${errorMessage(e)}`);
      } finally {
        setBusy(false);
      }
    },
    [navigate],
  );
  return { create, busy };
}
