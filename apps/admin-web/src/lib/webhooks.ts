export type DeliveryStatus = "pending" | "failing" | "delivered" | "abandoned";
export interface Subscription {
  id:string;url:string;events:string[];status:string;description:string|null;
  consecutive_failures:number;last_success_at:string|null;
}
export interface RecoveryReceipt {
  receipt_id:string;delivery_id:string;request_reference:string;
  queued_at:string;previous_attempts:number;delivery_id_preserved:true;
}
export interface Delivery {
  id:string;subscription_id:string;event:string;status:DeliveryStatus;attempts:number;
  last_attempt_at:string|null;next_attempt_at:string|null;last_response_status:number|null;
  created_at:string;recovery_blocked:string|null;recovery_receipt:RecoveryReceipt|null;
}
export function endpointLabel(value:string):string {
  try { return new URL(value).hostname; } catch { return "—"; }
}


// A type assertion does not strip runtime properties. Only these fields may cross
// the server-component boundary; legacy API error text may contain endpoint secrets.
export function recoveryFields(row:Delivery):Delivery {
  return {
    id:row.id,subscription_id:row.subscription_id,event:row.event,status:row.status,
    attempts:row.attempts,last_attempt_at:row.last_attempt_at,next_attempt_at:row.next_attempt_at,
    last_response_status:row.last_response_status,created_at:row.created_at,
    recovery_blocked:row.recovery_blocked,recovery_receipt:row.recovery_receipt,
  };
}
