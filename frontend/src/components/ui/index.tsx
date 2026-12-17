import { HTMLAttributes, ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, forwardRef } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../utils/cn";

const button = cva(
  "inline-flex items-center justify-center gap-2 rounded-md text-sm font-medium transition-colors disabled:opacity-50 disabled:pointer-events-none px-3 py-2",
  { variants: { variant: {
      primary: "bg-brand-600 text-white hover:bg-brand-700",
      outline: "border border-slate-300 bg-white hover:bg-slate-100",
      ghost: "hover:bg-slate-100",
      danger: "bg-red-600 text-white hover:bg-red-700" } },
    defaultVariants: { variant: "primary" } },
);
export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof button>>(
  ({ className, variant, ...p }, ref) => <button ref={ref} className={cn(button({ variant }), className)} {...p} />);

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(({ className, ...p }, ref) => (
  <input ref={ref} className={cn("w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500", className)} {...p} />));

export const Card = ({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) => (
  <div className={cn("rounded-lg border border-slate-200 bg-white shadow-sm", className)} {...rest}>{children}</div>);

const tones: Record<string, string> = {
  green: "bg-emerald-100 text-emerald-800", amber: "bg-amber-100 text-amber-800", red: "bg-red-100 text-red-800",
  blue: "bg-blue-100 text-blue-800", slate: "bg-slate-100 text-slate-700", violet: "bg-violet-100 text-violet-800",
};
export const Badge = ({ tone = "slate", children, title }: { tone?: keyof typeof tones | string; children: ReactNode; title?: string }) => (
  <span title={title} className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", tones[tone] ?? tones.slate)}>{children}</span>);

export const statusTone = (s: string) =>
  s === "READY" ? "green" : s === "FAILED" ? "red" : s === "PROCESSING" ? "blue" : "amber";
export const StatusBadge = ({ status }: { status: string }) => <Badge tone={statusTone(status)}>{status}</Badge>;

export const Spinner = () => <span role="status" aria-label="loading" className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-brand-600" />;
export const ErrorBox = ({ message }: { message: string }) => (
  <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{message}</div>);
export const Empty = ({ children }: { children: ReactNode }) => (
  <div className="rounded-md border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">{children}</div>);
export const Label = ({ children }: { children: ReactNode }) => <label className="mb-1 block text-xs font-medium text-slate-600">{children}</label>;
