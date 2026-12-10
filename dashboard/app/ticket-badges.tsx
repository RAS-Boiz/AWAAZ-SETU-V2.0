import { dueLabel, priorityStyles, type Ticket } from "./officer";

export function PriorityBadge({ ticket }: { ticket: Pick<Ticket, "priority" | "injury" | "emergency"> }) {
  const style = priorityStyles[ticket.priority] ?? priorityStyles.normal;
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${style.className}`}>
        {style.label}
      </span>
      {ticket.emergency && <span className="text-xs font-semibold text-rose-800">Emergency</span>}
      {ticket.injury && <span className="text-xs font-semibold text-rose-800">Injury reported</span>}
    </span>
  );
}

export function DueText({ deadline }: { deadline: string | null }) {
  const due = dueLabel(deadline);
  if (!due) return <span className="text-slate-500">No deadline</span>;
  return <span className={due.overdue ? "font-semibold text-rose-800" : "text-slate-700"}>{due.text}</span>;
}
