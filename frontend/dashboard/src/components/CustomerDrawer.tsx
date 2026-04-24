import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { useCustomerDetail } from "@/lib/queries";

export interface CustomerDrawerProps {
  customerId: string | null;
  onOpenChange: (open: boolean) => void;
}

export function CustomerDrawer({
  customerId,
  onOpenChange,
}: CustomerDrawerProps) {
  const detail = useCustomerDetail(customerId, {
    enabled: customerId !== null,
  });

  return (
    <Dialog open={customerId !== null} onOpenChange={onOpenChange}>
      <DialogContent aria-describedby="customer-drawer-desc">
        <DialogHeader>
          <DialogTitle>
            {detail.data?.name ?? detail.data?.phone ?? "Customer"}
          </DialogTitle>
          <DialogDescription id="customer-drawer-desc">
            {detail.data ? (
              <>
                {detail.data.phone} · acquired via{" "}
                {detail.data.acquisition_channel ?? "unknown"}
              </>
            ) : (
              "Loading customer profile…"
            )}
          </DialogDescription>
        </DialogHeader>

        {detail.isLoading ? (
          <p className="text-sm text-[--color-plantiva-ink-muted]">
            Loading…
          </p>
        ) : detail.isError ? (
          <p role="alert" className="text-sm text-[--color-plantiva-danger]">
            Could not load customer profile.
          </p>
        ) : detail.data ? (
          <div className="flex flex-col gap-4">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
              <dt className="text-[--color-plantiva-ink-muted]">
                CRM status
              </dt>
              <dd>
                <Badge>{detail.data.crm_status}</Badge>
              </dd>
              <dt className="text-[--color-plantiva-ink-muted]">Orders</dt>
              <dd>{detail.data.order_count}</dd>
              <dt className="text-[--color-plantiva-ink-muted]">
                Lifetime value
              </dt>
              <dd>₹{detail.data.lifetime_value}</dd>
              <dt className="text-[--color-plantiva-ink-muted]">
                Last order
              </dt>
              <dd>
                {detail.data.last_order_at
                  ? new Date(detail.data.last_order_at).toLocaleString()
                  : "—"}
              </dd>
            </dl>

            {detail.data.preferred_products.length > 0 ? (
              <div>
                <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-[--color-plantiva-ink-muted]">
                  Preferred products
                </h4>
                <ul className="flex flex-wrap gap-1.5 text-xs">
                  {detail.data.preferred_products.map((product) => (
                    <li
                      key={product}
                      className="rounded-full border border-[--color-plantiva-border] px-2 py-0.5"
                    >
                      {product}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div>
              <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-[--color-plantiva-ink-muted]">
                Recent orders
              </h4>
              {detail.data.orders.length === 0 ? (
                <p className="text-sm text-[--color-plantiva-ink-muted]">
                  No orders yet.
                </p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Order</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead>Total</TableHead>
                      <TableHead>Delivery</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {detail.data.orders.map((order) => (
                      <TableRow key={order.order_id}>
                        <TableCell className="font-mono text-xs">
                          {order.order_id}
                        </TableCell>
                        <TableCell>{order.status}</TableCell>
                        <TableCell>₹{order.total}</TableCell>
                        <TableCell>{order.delivery_date}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
