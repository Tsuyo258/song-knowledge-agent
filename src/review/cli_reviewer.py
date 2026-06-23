"""
CLI Reviewer — 命令行交互式审核界面

Human-in-the-Loop 审核的 CLI 实现。
逐首展示原始输入 + AI 建议 + 置信度，提供 A/E/R/S/Q 交互选项。

对应 PRD 第四章：人工审核界面
"""
import sys


class CLIReviewer:
    """CLI 交互式审核器"""

    def review_batch(self, items: list[dict]) -> list[dict]:
        """批量审核待定匹配项。

        Args:
            items: [
                {
                    "original": str,         # 原始输入曲名
                    "ai_suggestion": str,    # AI 建议匹配
                    "confidence": float,     # AI 置信度
                    "ai_reason": str,        # AI 推理理由
                    "review_id": int,        # 审核记录 ID
                },
                ...
            ]

        Returns:
            [
                {
                    "decision": str,          # 'approved' | 'edited' | 'rejected' | 'skipped'
                    "corrected_name": str,    # 人工修正后的曲名（仅 edited 时）
                },
                ...
            ]
        """
        total = len(items)
        decisions = []

        print(f"\n{'=' * 50}")
        print(f" 人工审核 ({total} songs pending)")
        print(f"{'=' * 50}")
        print(" [A]批准  [E]编辑  [R]拒绝  [S]跳过  [Q]退出")
        print()

        for i, item in enumerate(items, 1):
            original = item.get("original", "")
            suggested = item.get("ai_suggestion", "NOT_FOUND")
            confidence = item.get("confidence", 0.0)
            reason = item.get("ai_reason", "")

            print(f"--- Song {i}/{total} ---")
            print(f"  Input:    {original}")
            print(f"  AI match: {suggested}")
            print(f"  Confidence: {confidence:.2f}")
            if reason:
                print(f"  AI reason: {reason}")

            decision = self._prompt_decision()

            if decision == "quit":
                print("\n[Review] Exiting review session early.")
                # 剩余项标记为 skipped
                while len(decisions) < total:
                    decisions.append({
                        "decision": "skipped",
                        "corrected_name": "",
                    })
                break

            result = {"decision": decision, "corrected_name": ""}

            if decision == "edited":
                corrected = input("  Enter correct song name: ").strip()
                result["corrected_name"] = corrected
                print(f"  -> Corrected to: {corrected}")

            elif decision == "approved":
                print(f"  -> Approved: {suggested}")

            elif decision == "rejected":
                print(f"  -> Rejected")

            elif decision == "skipped":
                print(f"  -> Skipped (will review later)")

            decisions.append(result)
            print()

        # Summary
        approved = sum(1 for d in decisions if d["decision"] == "approved")
        edited = sum(1 for d in decisions if d["decision"] == "edited")
        rejected = sum(1 for d in decisions if d["decision"] == "rejected")
        skipped = sum(1 for d in decisions if d["decision"] == "skipped")

        print(f"{'=' * 50}")
        print(f" Review Complete: approved={approved} edited={edited} "
              f"rejected={rejected} skipped={skipped}")
        print(f"{'=' * 50}")

        return decisions

    def review_single(self, item: dict) -> dict:
        """审核单首曲目。

        Args:
            item: 审核项 dict

        Returns:
            决策 dict
        """
        results = self.review_batch([item])
        return results[0] if results else {"decision": "skipped", "corrected_name": ""}

    def _prompt_decision(self) -> str:
        """提示用户做出决策。

        Returns:
            'approved' | 'edited' | 'rejected' | 'skipped' | 'quit'
        """
        while True:
            choice = input("  [A/E/R/S/Q]: ").strip().lower()

            if choice == 'a':
                return "approved"
            elif choice == 'e':
                return "edited"
            elif choice == 'r':
                return "rejected"
            elif choice == 's':
                return "skipped"
            elif choice == 'q':
                # 二次确认退出
                confirm = input("  Confirm quit? (y/n): ").strip().lower()
                if confirm == 'y':
                    return "quit"
            else:
                print("  Invalid choice. Use: A=Approve E=Edit R=Reject S=Skip Q=Quit")
