import io
from typing import Dict, Any
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend for server/bot use
import matplotlib.pyplot as plt
import matplotlib.patches as patches

def generate_monthly_chart(summary: Dict[str, Any], currency: str = "EGP") -> io.BytesIO:
    """
    Generate a high-quality visualization of the monthly spending and budget.
    Returns a BytesIO stream containing the PNG image.
    """
    salary = summary.get('salary', 0.0)
    total_fixed = summary.get('total_fixed', 0.0)
    total_variable = summary.get('total_variable', 0.0)
    total_credits = summary.get('total_credits', 0.0)
    remaining_balance = summary.get('remaining_balance', 0.0)
    category_breakdown = summary.get('category_breakdown', [])

    # Modern color palette
    bg_color = "#1E1F29"
    card_color = "#282A36"
    text_color = "#F8F8F2"
    accent_green = "#50FA7B"
    accent_red = "#FF5555"
    accent_orange = "#FFB86C"
    accent_purple = "#BD93F9"
    accent_cyan = "#8BE9FD"
    accent_yellow = "#F1FA8C"
    accent_pink = "#FF79C6"

    cat_colors = [
        "#FF5555", "#FFB86C", "#F1FA8C", "#50FA7B", 
        "#8BE9FD", "#BD93F9", "#FF79C6", "#6272A4", "#44475A"
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 5.5), facecolor=bg_color)
    fig.patch.set_facecolor(bg_color)

    # --- LEFT CHART: Expense Breakdown (Donut) ---
    ax1.set_facecolor(bg_color)

    if category_breakdown and total_variable > 0:
        labels = [item['category'] for item in category_breakdown]
        values = [item['total'] for item in category_breakdown]
        
        # Explode the highest category slightly
        explode = [0.08 if i == 0 else 0.0 for i in range(len(values))]
        colors = cat_colors[:len(values)]

        wedges, texts, autotexts = ax1.pie(
            values, 
            labels=None, 
            autopct='%1.1f%%',
            pctdistance=0.75,
            explode=explode,
            colors=colors,
            startangle=140,
            wedgeprops=dict(width=0.45, edgecolor=bg_color, linewidth=2)
        )
        for autotext in autotexts:
            autotext.set_color(text_color)
            autotext.set_fontsize(10)
            autotext.set_weight('bold')

        # Legend with category names and amounts
        legend_labels = [f"{item['category']}: {item['total']:,.0f} {currency}" for item in category_breakdown]
        ax1.legend(
            wedges, legend_labels,
            title="Categories",
            title_fontsize=11,
            loc="center left",
            bbox_to_anchor=(0.95, 0.5),
            facecolor=card_color,
            edgecolor="#44475A",
            labelcolor=text_color,
            fontsize=9
        )
        ax1.set_title("Variable Expenses by Category", color=text_color, fontsize=13, weight='bold', pad=15)
    else:
        # If no variable expenses yet, show overall budget allocation (Fixed vs Remaining)
        alloc_labels = ["Fixed Expenses", "Remaining Balance"]
        alloc_values = [max(0.0, total_fixed), max(0.0, remaining_balance)]
        alloc_colors = [accent_purple, accent_green]

        if sum(alloc_values) == 0:
            alloc_values = [1]
            alloc_labels = ["Empty"]
            alloc_colors = ["#6272A4"]

        wedges, _, autotexts = ax1.pie(
            alloc_values,
            labels=None,
            autopct='%1.0f%%' if sum(alloc_values) > 0 else '',
            pctdistance=0.75,
            colors=alloc_colors,
            startangle=90,
            wedgeprops=dict(width=0.45, edgecolor=bg_color, linewidth=2)
        )
        for at in autotexts:
            at.set_color(text_color)
            at.set_fontsize(10)
            at.set_weight('bold')

        ax1.set_title("Budget Allocation", color=text_color, fontsize=13, weight='bold', pad=15)

    # Center circle annotation
    center_text = f"Remaining\n{remaining_balance:,.0f}\n{currency}"
    ax1.text(0, 0, center_text, ha='center', va='center', color=accent_green if remaining_balance >= 0 else accent_red, fontsize=11, weight='bold')

    # --- RIGHT CHART: Inflow vs Outflow Overview ---
    ax2.set_facecolor(bg_color)
    for spine in ax2.spines.values():
        spine.set_visible(False)

    bars_labels = ["Salary", "Credits", "Fixed Exp.", "Variable Exp.", "Remaining"]
    bars_values = [salary, total_credits, total_fixed, total_variable, remaining_balance]
    bars_colors = [
        accent_cyan,
        accent_yellow,
        accent_purple,
        accent_red,
        accent_green if remaining_balance >= 0 else accent_red
    ]

    y_pos = range(len(bars_labels))
    bars = ax2.barh(y_pos, bars_values, color=bars_colors, height=0.55, edgecolor=bg_color)

    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(bars_labels, color=text_color, fontsize=11, weight='bold')
    ax2.invert_yaxis()  # Top-down order
    ax2.set_title("Financial Flow Overview", color=text_color, fontsize=13, weight='bold', pad=15)
    ax2.tick_params(axis='x', colors=text_color, labelsize=9)
    ax2.grid(axis='x', color="#44475A", linestyle='--', alpha=0.5)

    # Value labels beside each bar
    for bar in bars:
        width = bar.get_width()
        x_pos = width + (max(bars_values) * 0.02 if max(bars_values) > 0 else 5)
        ax2.text(
            x_pos, 
            bar.get_y() + bar.get_height() / 2, 
            f"{width:,.0f} {currency}", 
            va='center', 
            ha='left' if width >= 0 else 'right',
            color=text_color, 
            fontsize=10, 
            weight='bold'
        )

    plt.tight_layout()

    buf = io.BytesIO()
    plt.savefig(buf, format='png', dpi=180, facecolor=bg_color, bbox_inches='tight')
    plt.close(fig)
    buf.seek(0)
    return buf


def generate_trend_chart(trends: list, currency: str = "EGP") -> io.BytesIO:
    """Generate a multi-month trend chart comparing Salary, Total Spent, and Total Saved."""
    bg_color = "#1E1F29"
    card_color = "#282A36"
    text_color = "#F8F8F2"

    fig, ax = plt.subplots(figsize=(9, 4.8), facecolor=bg_color)
    fig.patch.set_facecolor(bg_color)
    ax.set_facecolor(bg_color)
    for spine in ax.spines.values():
        spine.set_visible(False)

    if not trends:
        ax.text(0.5, 0.5, "No multi-month data yet", ha="center", va="center", color=text_color, fontsize=13)
    else:
        labels = [t["month_key"] for t in trends]
        salaries = [t["salary"] for t in trends]
        spent = [t["total_spent"] for t in trends]
        saved = [t["total_saved"] for t in trends]

        x = list(range(len(labels)))
        width = 0.26

        ax.bar([i - width for i in x], salaries, width=width, label="Salary", color="#8BE9FD")
        ax.bar(x, spent, width=width, label="Total Spent", color="#FF5555")
        ax.bar([i + width for i in x], saved, width=width, label="Total Saved", color="#50FA7B")

        ax.set_xticks(x)
        ax.set_xticklabels(labels, color=text_color, fontsize=10, weight="bold")
        ax.tick_params(axis="y", colors=text_color, labelsize=9)
        ax.grid(axis="y", color="#44475A", linestyle="--", alpha=0.5)
        ax.set_title(f"Multi-Month Financial Trend ({currency})", color=text_color, fontsize=13, weight="bold", pad=12)
        ax.legend(facecolor=card_color, edgecolor="#44475A", labelcolor=text_color, fontsize=9)

    plt.tight_layout()
    buf = io.BytesIO()
    plt.savefig(buf, format="png", dpi=180, facecolor=bg_color, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf
