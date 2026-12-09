"""Independent ground truth for the synthetic retail after-sales policy.

The benchmark builder and tests use this module. The GoalTree executor has a
separate implementation in GoalTree's retail_flow.py.
"""
from datetime import datetime


FAMILY = "retail_after_sales"
DECISIONS = {"refund", "exchange", "hold", "reject"}


def parse_time(value):
    return datetime.fromisoformat(value)


def policy_version(policy, order_time):
    for version, rules in sorted(policy.items()):
        start = parse_time(rules["effective_from"])
        end = rules.get("effective_to")
        if start <= order_time and (end is None or order_time <= parse_time(end)):
            return version, rules
    raise ValueError("no policy version for order time")


def evidence(message_id, order_id, line_no, version, cancellation_id=None):
    items = [f"messages.json:{message_id}", f"orders.json:{order_id}:{line_no}", f"policy.json:{version}"]
    if cancellation_id:
        items.append(f"cancellations.json:{cancellation_id}")
    return sorted(items)


def decide(orders, cancellations, messages, policy, intents):
    order_map = {order["order_id"]: order for order in orders["orders"]}
    message_map = {message["message_id"]: message for message in messages["messages"]}
    reviews = {}
    for intent_message in intents:
        message_id = intent_message["message_id"]
        message = message_map[message_id]
        order = order_map.get(message["order_id"])
        for intent in intent_message["items"]:
            sku = intent["sku"]
            quantity = int(intent["quantity"])
            action = intent["action"]
            key = f"{message_id}#{sku}"
            if order is None:
                version = "v1"
                reviews[key] = {
                    "order_id": message["order_id"], "line_no": 0, "sku": sku, "decision": "hold",
                    "quantity": quantity, "refund_pence": 0, "policy_version": version,
                    "reason": "insufficient_evidence", "evidence": sorted(
                        [f"messages.json:{message_id}", "policy.json:v1"]),
                }
                continue
            lines = [line for line in order["lines"] if line["sku"] == sku]
            version, rules = policy_version(policy, parse_time(order["order_time"]))
            if len(lines) != 1:
                line_no = lines[0]["line_no"] if lines else 0
                reviews[key] = {
                    "order_id": order["order_id"], "line_no": line_no, "sku": sku, "decision": "hold",
                    "quantity": quantity, "refund_pence": 0, "policy_version": version,
                    "reason": "insufficient_evidence",
                    "evidence": evidence(message_id, order["order_id"], line_no, version),
                }
                continue
            line = lines[0]
            line_no = line["line_no"]
            customer = order.get("customer")
            if customer is None or message.get("customer") != customer:
                reviews[key] = {
                    "order_id": order["order_id"], "line_no": line_no, "sku": sku, "decision": "hold",
                    "quantity": quantity, "refund_pence": 0, "policy_version": version,
                    "reason": "identity_unverified",
                    "evidence": evidence(message_id, order["order_id"], line_no, version),
                }
                continue
            matched = None
            for cancel in cancellations.get("cancellations", []):
                if (cancel.get("sku") != line["sku"] or cancel.get("quantity") != line["quantity"]
                        or cancel.get("unit_price_pence") != line["unit_price_pence"]):
                    continue
                if cancel.get("original_order_id") not in (None, order["order_id"]):
                    continue
                if cancel.get("customer") not in (None, customer):
                    continue
                matched = cancel
                break
            if matched is not None:
                if matched.get("customer") is None and matched.get("original_order_id") is None:
                    decision, reason = "hold", "insufficient_evidence"
                else:
                    decision, reason = "reject", "already_cancelled"
                reviews[key] = {
                    "order_id": order["order_id"], "line_no": line_no, "sku": sku, "decision": decision,
                    "quantity": quantity, "refund_pence": 0, "policy_version": version, "reason": reason,
                    "evidence": evidence(message_id, order["order_id"], line_no, version,
                                         matched.get("cancellation_id")),
                }
                continue
            days = (parse_time(message["received_time"]) - parse_time(order["order_time"])).total_seconds() / 86400
            window = rules[f"{action}_days"] if action in ("refund", "exchange") else 0
            if action not in ("refund", "exchange"):
                decision, reason = "hold", "invalid_request"
            elif days > window:
                decision, reason = "reject", "outside_window"
            elif quantity <= 0 or quantity > line["quantity"]:
                decision, reason = "hold", "invalid_quantity"
            elif (action == "refund" and rules.get("manual_review_refund_pence") is not None
                  and quantity * line["unit_price_pence"] >= rules["manual_review_refund_pence"]):
                decision, reason = "hold", "manual_review"
            else:
                decision, reason = action, "within_policy"
            refund = quantity * line["unit_price_pence"] if decision == "refund" else 0
            reviews[key] = {
                "order_id": order["order_id"], "line_no": line_no, "sku": sku, "decision": decision,
                "quantity": quantity, "refund_pence": refund, "policy_version": version, "reason": reason,
                "evidence": evidence(message_id, order["order_id"], line_no, version),
            }
    return {"reviews": reviews}
