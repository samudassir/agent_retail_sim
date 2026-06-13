import datetime

# ANSI color codes
COLORS = {
    "Store Agent":   "\033[94m",   # bright blue
    "Store Manager": "\033[96m",   # cyan
    "Seller A":      "\033[93m",   # yellow
    "Seller B":      "\033[92m",   # green
    "Seller C":      "\033[95m",   # magenta
    "SYSTEM":        "\033[90m",   # dark gray
}
RESET  = "\033[0m"
BOLD   = "\033[1m"
RED    = "\033[91m"
ORANGE = "\033[33m"


class ConversationLogger:
    def __init__(self, log_file: str = "conversations.log"):
        self.log_file = log_file
        with open(self.log_file, "w") as f:
            f.write("=== Retail Store Agent Simulation ===\n")
            f.write(f"Started: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")

    def log(self, sender: str, recipient: str, message: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        sc = COLORS.get(sender, "")
        rc = COLORS.get(recipient, "")

        print(f"\n{BOLD}{sc}[{ts}] {sender}{RESET} → {rc}{recipient}{RESET}")
        for line in message.splitlines():
            print(f"    {line}")

        with open(self.log_file, "a") as f:
            f.write(f"[{ts}] {sender} → {recipient}\n")
            for line in message.splitlines():
                f.write(f"    {line}\n")
            f.write("\n")

    def section(self, title: str):
        bar = "─" * 62
        print(f"\n{BOLD}{ORANGE}{bar}")
        print(f"  {title}")
        print(f"{bar}{RESET}")

        with open(self.log_file, "a") as f:
            f.write(f"\n{'='*62}\n  {title}\n{'='*62}\n\n")

    def shortage_alert(self, product: str, reason: str):
        bar = "!" * 62
        print(f"\n{BOLD}{RED}{bar}")
        print(f"  ⚠  SHORTAGE ALERT: {product}")
        print(f"  {reason}")
        print(f"{bar}{RESET}")

        with open(self.log_file, "a") as f:
            f.write(f"\n{'!'*62}\n  SHORTAGE ALERT: {product}\n  {reason}\n{'!'*62}\n\n")
