import * as React from 'react';
import { WORKFLOW_LABEL, WORKFLOW_STATUSES, type WorkflowStatus } from '../../lib/app-types';
import { Badge, type BadgeProps } from './ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './ui/select';

export const WORKFLOW_VARIANT: Record<WorkflowStatus, NonNullable<BadgeProps['variant']>> = {
  saved: 'muted',
  in_progress: 'info',
  completed: 'success',
  deleted: 'danger',
};

export const WorkflowBadge: React.FC<{ status: WorkflowStatus }> = ({ status }) => <Badge variant={WORKFLOW_VARIANT[status]}>{WORKFLOW_LABEL[status]}</Badge>;

/** 작업 상태(저장/진행중/완료/삭제) 선택 */
export const WorkflowSelect: React.FC<{ value: WorkflowStatus; onChange: (s: WorkflowStatus) => void; label: string; disabled?: boolean; className?: string }> = ({ value, onChange, label, disabled, className }) => (
  <Select value={value} onValueChange={(v) => onChange(v as WorkflowStatus)} disabled={disabled}>
    <SelectTrigger size="sm" aria-label={label} className={className ?? 'w-28'}>
      <SelectValue />
    </SelectTrigger>
    <SelectContent>
      {WORKFLOW_STATUSES.map((s) => (
        <SelectItem key={s} value={s}>
          <span className="flex items-center gap-2">
            <span className={`inline-block size-2 rounded-full ${s === 'saved' ? 'bg-muted-foreground' : s === 'in_progress' ? 'bg-primary' : s === 'completed' ? 'bg-success' : 'bg-destructive'}`} aria-hidden />
            {WORKFLOW_LABEL[s]}
          </span>
        </SelectItem>
      ))}
    </SelectContent>
  </Select>
);
