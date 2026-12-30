import React from 'react';
import { AlertOctagonIcon, ArrowRightIcon, ClipboardCheckIcon, TriangleAlertIcon } from 'lucide-react';
import type { Issue } from '../../lib/validate';
import { APPROVAL_STEP_CODES, splitIssues } from '../../lib/issues';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from './ui/dialog';

export type EditorTab = 'listing' | 'photos' | 'compare' | 'approval' | 'preview';

export const TAB_LABEL: Record<EditorTab, string> = {
  listing: '매물·사무소',
  photos: '사진',
  compare: '주변 매물 비교',
  approval: '검증·승인·내보내기',
  preview: '미리보기',
};

export { APPROVAL_STEP_CODES, splitIssues };

/** 검증 항목의 field 경로로 고칠 수 있는 탭을 찾는다 */
export function tabOfIssue(i: Issue): EditorTab | undefined {
  const f = i.field ?? '';
  if (f.startsWith('listing') || f.startsWith('office')) return 'listing';
  if (f.startsWith('photos')) return 'photos';
  if (f.startsWith('comparison')) return 'compare';
  if (f.startsWith('approval')) return 'approval';
  return undefined;
}

const IssueCard: React.FC<{ issue: Issue; kind: 'error' | 'approval' | 'warn'; onGoto: (tab: EditorTab) => void }> = ({ issue, kind, onGoto }) => {
  const tab = tabOfIssue(issue);
  const Icon = kind === 'error' ? AlertOctagonIcon : kind === 'approval' ? ClipboardCheckIcon : TriangleAlertIcon;
  const tone = kind === 'error' ? 'border-destructive/40 bg-destructive/5' : kind === 'approval' ? 'border-primary/30 bg-primary/5' : 'border-warning/40 bg-warning/10';
  const iconTone = kind === 'error' ? 'text-destructive' : kind === 'approval' ? 'text-primary' : 'text-warning';
  return (
    <li className={`flex gap-3 rounded-lg border p-3 ${tone}`} data-testid="issue-card" data-code={issue.code}>
      <Icon className={`mt-0.5 size-5 shrink-0 ${iconTone}`} aria-hidden />
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <p className="text-sm leading-relaxed font-medium">{issue.message}</p>
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          {tab ? <Badge variant="muted">{TAB_LABEL[tab]}</Badge> : null}
          {issue.manualReview ? <Badge variant="warning">수동 검토 필요</Badge> : null}
          <code>{issue.code}</code>
        </div>
      </div>
      {tab ? (
        <Button size="sm" variant="outline" className="shrink-0 self-center" onClick={() => onGoto(tab)}>
          고치러 가기 <ArrowRightIcon />
        </Button>
      ) : null}
    </li>
  );
};

const Group: React.FC<{ title: string; note?: string; issues: Issue[]; kind: 'error' | 'approval' | 'warn'; onGoto: (tab: EditorTab) => void }> = ({ title, note, issues, kind, onGoto }) =>
  issues.length ? (
    <section className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">
        {title} <span className="text-muted-foreground">({issues.length})</span>
      </h3>
      {note ? <p className="text-xs text-muted-foreground">{note}</p> : null}
      <ul className="flex flex-col gap-2">
        {issues.map((i, n) => (
          <IssueCard key={`${i.code}-${i.field ?? ''}-${n}`} issue={i} kind={kind} onGoto={onGoto} />
        ))}
      </ul>
    </section>
  ) : null;

/** 게시 차단 사유를 카드 형식으로 보여 주는 창 */
export const IssueCardsDialog: React.FC<{ open: boolean; onOpenChange: (o: boolean) => void; blockingErrors: Issue[]; warnings: Issue[]; onGoto: (tab: EditorTab) => void }> = ({ open, onOpenChange, blockingErrors, warnings, onGoto }) => {
  const { blocking, approval } = splitIssues(blockingErrors);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>게시 전 차단 사유 {blocking.length}건</DialogTitle>
          <DialogDescription>아래 항목을 해결해야 게시용 MP4를 만들 수 있습니다. 검토용(워터마크) 미리보기는 차단과 상관없이 만들 수 있습니다. 이 검증은 적법성이나 적정 가격을 보증하지 않습니다.</DialogDescription>
        </DialogHeader>
        {!blocking.length ? <p className="text-sm text-success">데이터 수정이 필요한 차단 사유가 없습니다.</p> : null}
        <Group title="차단 사유" issues={blocking} kind="error" onGoto={onGoto} />
        <Group title="승인 단계에서 해결" note="다른 차단 사유를 모두 해결한 뒤 ‘검증·승인·내보내기’ 탭에서 담당 개업공인중개사가 승인합니다." issues={approval} kind="approval" onGoto={onGoto} />
        <Group title="경고·수동 검토" note="게시를 막지는 않지만 담당자가 직접 확인해야 하는 항목입니다." issues={warnings} kind="warn" onGoto={onGoto} />
      </DialogContent>
    </Dialog>
  );
};
