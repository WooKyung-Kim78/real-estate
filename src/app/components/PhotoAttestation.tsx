import React from 'react';
import { ShieldCheckIcon } from 'lucide-react';
import { attestationState, clearPhotoConfirmation, confirmAllPhotos, PHOTO_ATTESTATION_ITEMS } from '../../lib/photoAttestation';
import type { Project } from '../../lib/schema';
import { Alert, AlertDescription } from './ui/alert';
import { Checkbox } from './ui/checkbox';

const today = () => new Date().toLocaleDateString('sv-SE');

/** 사진 확인을 한 곳에서 한 번만 한다. 사진마다 체크하지 않는다. */
export const PhotoAttestation: React.FC<{ project: Project; mutate: (fn: (p: Project) => Project) => void }> = ({ project, mutate }) => {
  const s = attestationState(project);
  const by = project.office.brokerName.trim();
  const disabled = s.total === 0 || (s.blocked.length > 0 && !s.checked);
  return (
    <div className="my-3 flex flex-col gap-3 rounded-lg border-2 border-primary/40 bg-primary/5 p-4" data-testid="photo-attestation">
      <div className="flex items-center gap-2 font-semibold">
        <ShieldCheckIcon className="size-5 text-primary" /> 사진 확인 (한 번만 체크)
      </div>
      <p className="text-sm text-muted-foreground">영상에 쓰는 사진 전체에 대해 아래 내용을 확인해야 게시용 영상을 만들 수 있습니다. 앱이 사진을 대신 검토하지 않으며 확인 책임은 담당 개업공인중개사에게 있습니다.</p>
      <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">
        {PHOTO_ATTESTATION_ITEMS.map((t) => (
          <li key={t}>{t}</li>
        ))}
      </ul>
      {s.blocked.length > 0 ? (
        <Alert variant="warning">
          <AlertDescription>
            ‘개인정보 노출 있음’ 또는 생성형 보정으로 표시된 사진 {s.blocked.length}장({s.blocked.map((p) => p.photoId).join(', ')})이 있어 확인할 수 없습니다. 해당 사진의 ‘영상에 사용’을 해제하거나 사진을 교체하세요.
          </AlertDescription>
        </Alert>
      ) : null}
      <label className="flex cursor-pointer items-start gap-3 text-sm font-medium">
        <Checkbox
          className="mt-0.5"
          aria-label="위 내용을 모두 확인했습니다"
          checked={s.checked}
          disabled={disabled}
          onCheckedChange={(v) => mutate((p) => (v === true ? confirmAllPhotos(p, by, today()) : clearPhotoConfirmation(p)))}
        />
        <span>
          위 내용을 영상용 사진 {s.total}장 모두에 대해 확인했습니다.
          <span className={s.checked ? 'ml-2 text-emerald-600' : 'ml-2 text-amber-600'}>{s.total === 0 ? '영상에 사용할 사진이 없습니다' : s.checked ? `확인 완료 (${s.confirmed}/${s.total}장)` : `확인 전 (${s.confirmed}/${s.total}장)`}</span>
        </span>
      </label>
    </div>
  );
};
