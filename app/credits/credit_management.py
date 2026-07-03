import logging

# services/credit_service.py
from decimal import Decimal
import time
import uuid
from typing import Any, Optional, TypedDict, TYPE_CHECKING


from app.database.operations import CreditTransaction, DatabaseOperations
from app.database.schemas import ModelUsageLogs
from app.supabase.server import supabase
  
logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.agent.builder.config import ModelConfig

class InsufficientCreditsError(Exception):
    pass

class CreditManagement:
    def __init__(self, user_id):
        self.user_id = user_id
    
    def get_user_balance(self, user_id: str) -> Decimal:
        """Get current credit balance for user"""
        user = DatabaseOperations.get_user(user_id)

        # Never assume "0" on DB failures; that can corrupt balances.
        if user is None:
            raise RuntimeError(
                f"Unable to load user balance for user_id={user_id} (DB read failed or user missing)"
            )
        return Decimal(str(user.get("credit_balance", 0)))
    
    def check_sufficient_credits(self, user_id: str, amount: Decimal) -> bool:
        """Check if user has enough credits"""
        balance = self.get_user_balance(user_id)
        return balance >= amount
    
    def deduct_credits(
        self,
        amount: Decimal,
        transaction_type: str, 
        description: str,
        offset: float = 0,
        metadata: Optional[dict] = None 
    ) -> dict:
        """Deduct credits from user account"""
        trace_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()
        logger.info(
            "Credit deduction start trace_id=%s user_id=%s amount=%s offset=%s transaction_type=%s",
            trace_id,
            self.user_id,
            amount,
            offset,
            transaction_type,
        )
        normalized_amount = Decimal(str(amount))
        logger.info("Credit deduction step trace_id=%s step=get_user_balance_start", trace_id)
        t0 = time.perf_counter()
        balance_before = self.get_user_balance(self.user_id)
        logger.info(
            "Credit deduction step trace_id=%s step=get_user_balance_done elapsed_ms=%d balance_before=%s",
            trace_id,
            int((time.perf_counter() - t0) * 1000),
            balance_before,
        )

        #TODO Not sure how to restrict if credits are used anyways, we can let them go over board for now since we check before flow starts
        # if balance_before < normalized_amount:
        #     raise InsufficientCreditsError(
        #         f"Insufficient credits. Balance: ${balance_before}, Required: ${normalized_amount}"
        #     )

        balance_after = balance_before - normalized_amount - Decimal(str(offset))

        logger.info(
            "Credit deduction step trace_id=%s step=update_user_start credit_balance=%s",
            trace_id,
            balance_after,
        )

        t1 = time.perf_counter()
        updated_user = DatabaseOperations.update_user(
            self.user_id, {"credit_balance": balance_after}
        )
        
        logger.info(
            "Credit deduction step trace_id=%s step=update_user_done elapsed_ms=%d updated=%s",
            trace_id,
            int((time.perf_counter() - t1) * 1000),
            bool(updated_user),
        )
        if not updated_user:
            raise RuntimeError(
                f"Failed to update credit balance for user_id={self.user_id}"
            )

        transaction: CreditTransaction = {
            "user_id": self.user_id,
            "amount": -normalized_amount,
            "balance_after": balance_after,
            "transaction_type": transaction_type,
            "description": description,
            "metadata": metadata,
        }

        logger.info("Credit deduction step trace_id=%s step=insert_credit_transaction_start", trace_id)
        t2 = time.perf_counter()
        DatabaseOperations.insert_credit_transaction(transaction)
        logger.info(
            "Credit deduction step trace_id=%s step=insert_credit_transaction_done elapsed_ms=%d",
            trace_id,
            int((time.perf_counter() - t2) * 1000),
        )

        logger.info(
            "Deducted credits for user_id=%s amount=%s offset=%s balance_before=%s balance_after=%s metadata=%s",
            self.user_id,
            normalized_amount,
            offset,
            balance_before,
            balance_after,
            metadata,
        )
        logger.info(
            "Credit deduction done trace_id=%s elapsed_ms=%d",
            trace_id,
            int((time.perf_counter() - started) * 1000),
        )

        return {
            "user_id": self.user_id,
            "amount": normalized_amount,
            "offset": Decimal(str(offset)),
            "balance_before": balance_before,
            "balance_after": balance_after,
            "metadata": metadata,
        }
 
    
    @staticmethod
    def log_llm_usage(
        user_id: str,
        project_id: str,
        conversation_id: str, #thread_id
        call_id: str,
        model_config: "ModelConfig",
        input_tokens: int,
        output_tokens: int,
    ):
        """
        Logs and calculates LLM usage cost based on OpenRouter model pricing.

        Args:
            user_id: ID of the user invoking the model.
            project_id: Associated project ID.
            conversation_id: Conversation or thread ID.
            model_config: ModelConfig object containing pricing info.
            input_tokens: Number of input tokens used in the request.
            output_tokens: Number of output tokens generated.

        Returns:
            dict: Usage summary including cost details.
        """

        try:
            
            # 1. Compute per-token cost
            input_cost = (input_tokens / 1_000_000) * model_config.input_usd_per_mill
            output_cost = (output_tokens / 1_000_000) * model_config.output_usd_per_mill
            total_cost = round(input_cost + output_cost, 8)  # round for cleaner logs

            # 2. Insert log
            log = ModelUsageLogs(
                user_id=user_id,
                project_id=project_id,
                thread_id=conversation_id,
                call_id=call_id,
                model_name=model_config.model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost=total_cost,
            )

            DatabaseOperations.insert_model_usage_log(log)


        except Exception as e:
            print("Error logging LLM Usage: ", e)

    @staticmethod
    def calculate_model_cost(input_tokens: int, output_tokens: int, model_config: "ModelConfig"):
        input_cost = (input_tokens / 1_000_000) * model_config.input_usd_per_mill
        output_cost = (output_tokens / 1_000_000) * model_config.output_usd_per_mill
        total_cost = round(input_cost + output_cost, 8)  # round for cleaner logs
        return total_cost


  
        
