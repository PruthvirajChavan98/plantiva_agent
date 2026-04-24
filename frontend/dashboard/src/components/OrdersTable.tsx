import { Fragment, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/cn";
import type { StaffOrderSummaryDTO } from "@/lib/protocol";

export interface OrdersTableProps {
  orders: StaffOrderSummaryDTO[];
  onPack: (orderId: string) => void;
  onDeliver: (orderId: string) => void;
  busyOrderId: string | null;
}

const STATUS_VARIANT: Record<
  string,
  "neutral" | "success" | "warning" | "danger"
> = {
  confirmed: "warning",
  packed: "neutral",
  delivered: "success",
  cancelled: "danger",
  pending_payment: "neutral",
};

export function OrdersTable({
  orders,
  onPack,
  onDeliver,
  busyOrderId,
}: OrdersTableProps) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  if (orders.length === 0) {
    return (
      <p className="rounded-md border border-dashed border-[--color-plantiva-border] bg-white p-8 text-center text-sm text-[--color-plantiva-ink-muted]">
        No orders for this date.
      </p>
    );
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="w-8" />
          <TableHead>Order</TableHead>
          <TableHead>Customer</TableHead>
          <TableHead>Items</TableHead>
          <TableHead>Total</TableHead>
          <TableHead>Status</TableHead>
          <TableHead className="text-right">Actions</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {orders.map((order) => {
          const isExpanded = expanded[order.order_id];
          const isBusy = busyOrderId === order.order_id;
          return (
            <Fragment key={order.order_id}>
              <TableRow data-testid={`order-row-${order.order_id}`}>
                <TableCell>
                  <button
                    type="button"
                    className="inline-flex h-6 w-6 items-center justify-center rounded text-[--color-plantiva-ink-muted] hover:text-[--color-plantiva-ink] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[--color-plantiva-primary]"
                    aria-label={
                      isExpanded
                        ? `Collapse items for ${order.order_id}`
                        : `Expand items for ${order.order_id}`
                    }
                    aria-expanded={isExpanded}
                    onClick={() =>
                      { setExpanded((s) => ({
                        ...s,
                        [order.order_id]: !isExpanded,
                      })); }
                    }
                  >
                    {isExpanded ? (
                      <ChevronDown aria-hidden className="h-4 w-4" />
                    ) : (
                      <ChevronRight aria-hidden className="h-4 w-4" />
                    )}
                  </button>
                </TableCell>
                <TableCell className="font-mono text-xs">
                  {order.order_id}
                </TableCell>
                <TableCell>
                  <div className="font-medium">
                    {order.customer_name ?? "—"}
                  </div>
                  <div className="text-xs text-[--color-plantiva-ink-muted]">
                    {order.customer_phone}
                  </div>
                </TableCell>
                <TableCell className="text-xs text-[--color-plantiva-ink-muted]">
                  {order.items.length} line
                  {order.items.length === 1 ? "" : "s"}
                </TableCell>
                <TableCell className="font-semibold">
                  ₹{order.total}
                </TableCell>
                <TableCell>
                  <Badge
                    variant={STATUS_VARIANT[order.status] ?? "neutral"}
                  >
                    {order.status.replace("_", " ")}
                  </Badge>
                </TableCell>
                <TableCell className="text-right">
                  <div className="flex justify-end gap-2">
                    {order.status === "confirmed" ? (
                      <Button
                        size="sm"
                        onClick={() => { onPack(order.order_id); }}
                        disabled={isBusy}
                      >
                        Pack
                      </Button>
                    ) : null}
                    {order.status === "packed" ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => { onDeliver(order.order_id); }}
                        disabled={isBusy}
                      >
                        Deliver
                      </Button>
                    ) : null}
                  </div>
                </TableCell>
              </TableRow>
              {isExpanded ? (
                <TableRow
                  className={cn(
                    "bg-[--color-plantiva-surface-muted]",
                    "hover:bg-[--color-plantiva-surface-muted]",
                  )}
                >
                  <TableCell />
                  <TableCell colSpan={6}>
                    <ul className="divide-y divide-[--color-plantiva-border]">
                      {order.items.map((item) => (
                        <li
                          key={`${order.order_id}-${item.product_id}`}
                          className="flex items-center justify-between py-1.5 text-xs"
                        >
                          <span>
                            {item.product_name}
                            <span className="ml-2 text-[--color-plantiva-ink-muted]">
                              {item.quantity} {item.unit}
                            </span>
                          </span>
                          <span className="text-[--color-plantiva-ink-muted]">
                            ₹{item.price_at_order}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </TableCell>
                </TableRow>
              ) : null}
            </Fragment>
          );
        })}
      </TableBody>
    </Table>
  );
}
