import { useMemo, useState } from "react";
import { Input } from "@/components/ui/input";
import { OrdersTable } from "@/components/OrdersTable";
import { useOrdersByDate, useUpdateOrderStatus } from "@/lib/queries";

/**
 * Ops tab — today's deliveries + tomorrow's packing list.
 *
 * Spec §777-783:
 *   - Today's delivery list (confirmed orders for today)
 *   - Tomorrow's packing list (confirmed orders for tomorrow)
 *   - Pack button: confirmed → packed
 *   - Deliver button: packed → delivered
 *   - 30-second auto-refresh (handled in useOrdersByDate refetchInterval)
 */

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export function OpsTab() {
  const today = useMemo(() => isoDate(new Date()), []);
  const tomorrow = useMemo(() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    return isoDate(d);
  }, []);

  const [customDate, setCustomDate] = useState<string | null>(null);
  const deliveryDate = customDate ?? today;
  const packingDate = customDate ?? tomorrow;

  // Delivery list: today's `confirmed` + `packed`.
  const deliveryList = useOrdersByDate({
    date: deliveryDate,
    statuses: "confirmed,packed",
  });
  // Packing list: tomorrow's `confirmed`.
  const packingList = useOrdersByDate({
    date: packingDate,
    statuses: "confirmed",
  });

  const updateStatus = useUpdateOrderStatus();

  const handlePack = (orderId: string): void => {
    updateStatus.mutate({ orderId, status: "packed" });
  };
  const handleDeliver = (orderId: string): void => {
    updateStatus.mutate({ orderId, status: "delivered" });
  };
  const busyOrderId = updateStatus.isPending ? updateStatus.variables.orderId : null;

  return (
    <section className="flex flex-col gap-8">
      <header className="flex items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-[--color-plantiva-ink]">
            Operations
          </h2>
          <p className="text-sm text-[--color-plantiva-ink-muted]">
            Auto-refreshes every 30 seconds.
          </p>
        </div>
        <label
          htmlFor="ops-override-date"
          className="flex flex-col gap-1 text-xs text-[--color-plantiva-ink-muted]"
        >
          Override date
          <Input
            id="ops-override-date"
            type="date"
            value={customDate ?? ""}
            onChange={(e) => {
              setCustomDate(e.target.value === "" ? null : e.target.value);
            }}
            className="w-[200px]"
          />
        </label>
      </header>

      <div>
        <h3 className="mb-2 text-sm font-semibold text-[--color-plantiva-ink]">
          Deliveries {customDate === null ? "today" : `on ${deliveryDate}`}
        </h3>
        {deliveryList.isLoading ? (
          <p className="text-sm text-[--color-plantiva-ink-muted]">Loading…</p>
        ) : deliveryList.isError ? (
          <p role="alert" className="text-sm text-[--color-plantiva-danger]">
            Could not load orders for {deliveryDate}.
          </p>
        ) : (
          <OrdersTable
            orders={deliveryList.data?.orders ?? []}
            onPack={handlePack}
            onDeliver={handleDeliver}
            busyOrderId={busyOrderId}
          />
        )}
      </div>

      <div>
        <h3 className="mb-2 text-sm font-semibold text-[--color-plantiva-ink]">
          Packing list for {customDate === null ? "tomorrow" : packingDate}
        </h3>
        {packingList.isLoading ? (
          <p className="text-sm text-[--color-plantiva-ink-muted]">Loading…</p>
        ) : packingList.isError ? (
          <p role="alert" className="text-sm text-[--color-plantiva-danger]">
            Could not load orders for {packingDate}.
          </p>
        ) : (
          <OrdersTable
            orders={packingList.data?.orders ?? []}
            onPack={handlePack}
            onDeliver={handleDeliver}
            busyOrderId={busyOrderId}
          />
        )}
      </div>
    </section>
  );
}
