import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { CustomerDrawer } from "@/components/CustomerDrawer";
import {
  useCustomers,
  useTriggerCrmRecompute,
  useTriggerReengagement,
} from "@/lib/queries";
import {
  CRM_STATUSES,
  CUSTOMER_SORT_KEYS,
  DEFAULT_CUSTOMER_SORT,
  type CustomerSortKey,
} from "@/lib/protocol";

const STATUS_LABEL: Record<string, string> = {
  all: "All",
  new: "New",
  active: "Active",
  at_risk: "At risk",
  churned: "Churned",
};

const SORT_LABEL: Record<CustomerSortKey, string> = {
  last_order_at_desc: "Most recent order",
  last_order_at_asc: "Oldest order",
  ltv_desc: "Highest LTV",
  ltv_asc: "Lowest LTV",
  order_count_desc: "Most orders",
  order_count_asc: "Fewest orders",
  created_at_desc: "Newest customers",
  created_at_asc: "Oldest customers",
};

const STATUS_VARIANT: Record<string, "neutral" | "success" | "warning" | "danger"> = {
  active: "success",
  new: "neutral",
  at_risk: "warning",
  churned: "danger",
};

export function CustomersTab() {
  const [status, setStatus] = useState<string>("all");
  const [sort, setSort] = useState<CustomerSortKey>(DEFAULT_CUSTOMER_SORT);
  const [page, setPage] = useState(1);
  const pageSize = 25;
  const [activeCustomerId, setActiveCustomerId] = useState<string | null>(null);

  const customers = useCustomers({ status, sort, page, pageSize });
  const recompute = useTriggerCrmRecompute();
  const reengage = useTriggerReengagement();

  const totalPages = Math.max(1, Math.ceil((customers.data?.total ?? 0) / pageSize));

  return (
    <section className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-[--color-plantiva-ink]">
            Customers
          </h2>
          <p className="text-sm text-[--color-plantiva-ink-muted]">
            CRM view — click a row for history.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="secondary"
            disabled={recompute.isPending}
            onClick={() => {
              recompute.mutate();
            }}
          >
            {recompute.isPending ? "Recomputing…" : "Recompute CRM"}
          </Button>
          <Button
            size="sm"
            variant="secondary"
            disabled={reengage.isPending}
            onClick={() => {
              reengage.mutate();
            }}
          >
            {reengage.isPending ? "Sending…" : "Send reengagement blast"}
          </Button>
        </div>
      </header>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 text-xs text-[--color-plantiva-ink-muted]">
          <span id="customers-status-label">Status</span>
          <Select
            value={status}
            onValueChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
          >
            <SelectTrigger
              className="w-[140px]"
              aria-labelledby="customers-status-label"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{STATUS_LABEL.all}</SelectItem>
              {CRM_STATUSES.map((s) => (
                <SelectItem key={s} value={s}>
                  {STATUS_LABEL[s]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-2 text-xs text-[--color-plantiva-ink-muted]">
          <span id="customers-sort-label">Sort</span>
          <Select
            value={sort}
            onValueChange={(v) => {
              setSort(v as CustomerSortKey);
            }}
          >
            <SelectTrigger className="w-[200px]" aria-labelledby="customers-sort-label">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {CUSTOMER_SORT_KEYS.map((key) => (
                <SelectItem key={key} value={key}>
                  {SORT_LABEL[key]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {recompute.isSuccess ? (
        <p role="status" className="text-xs text-[--color-plantiva-ink-muted]">
          CRM recompute: {recompute.data.detail}
        </p>
      ) : null}
      {reengage.isSuccess ? (
        <p role="status" className="text-xs text-[--color-plantiva-ink-muted]">
          Reengagement blast: {reengage.data.detail}
        </p>
      ) : null}

      {customers.isLoading ? (
        <p className="text-sm text-[--color-plantiva-ink-muted]">Loading…</p>
      ) : customers.isError ? (
        <p role="alert" className="text-sm text-[--color-plantiva-danger]">
          Could not load customers.
        </p>
      ) : (customers.data?.rows.length ?? 0) === 0 ? (
        <p className="rounded-md border border-dashed border-[--color-plantiva-border] bg-white p-8 text-center text-sm text-[--color-plantiva-ink-muted]">
          No customers match this filter.
        </p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Customer</TableHead>
              <TableHead>Phone</TableHead>
              <TableHead>Orders</TableHead>
              <TableHead>LTV</TableHead>
              <TableHead>Last order</TableHead>
              <TableHead>CRM</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {customers.data?.rows.map((row) => (
              <TableRow
                key={row.id}
                data-testid={`customer-row-${row.id}`}
                onClick={() => {
                  setActiveCustomerId(row.id);
                }}
                className="cursor-pointer"
              >
                <TableCell>{row.name ?? "—"}</TableCell>
                <TableCell className="font-mono text-xs">{row.phone}</TableCell>
                <TableCell>{row.order_count}</TableCell>
                <TableCell>₹{row.lifetime_value}</TableCell>
                <TableCell>
                  {row.last_order_at
                    ? new Date(row.last_order_at).toLocaleDateString()
                    : "—"}
                </TableCell>
                <TableCell>
                  <Badge variant={STATUS_VARIANT[row.crm_status] ?? "neutral"}>
                    {row.crm_status}
                  </Badge>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      <nav
        className="flex items-center justify-between text-xs text-[--color-plantiva-ink-muted]"
        aria-label="Pagination"
      >
        <span>
          Page {page} of {totalPages} · {customers.data?.total ?? 0} customers
        </span>
        <div className="flex gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={page <= 1}
            onClick={() => {
              setPage((p) => Math.max(1, p - 1));
            }}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={page >= totalPages}
            onClick={() => {
              setPage((p) => p + 1);
            }}
          >
            Next
          </Button>
        </div>
      </nav>

      <CustomerDrawer
        customerId={activeCustomerId}
        onOpenChange={(open) => {
          if (!open) setActiveCustomerId(null);
        }}
      />
    </section>
  );
}
