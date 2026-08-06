//+------------------------------------------------------------------+
//| ArgusStage1Probe.mq5                                             |
//| Stage 1 proof — runs INSIDE the MT5 terminal (works on the Mac  |
//| app, which executes MQL5 natively). Mirrors                      |
//| scripts/stage1_mt5_probe.py:                                     |
//|   1. verifies the account is a DEMO (refuses otherwise)          |
//|   2. reads a live tick for the chart symbol                      |
//|   3. optionally places + closes a 0.01-lot test trade            |
//|   4. pushes an account snapshot to Supabase, so the admin        |
//|      portal's tiles flip from "awaiting MT5" to live numbers     |
//|                                                                  |
//| Install (Mac app or Windows terminal, same steps):               |
//|   1. In MT5: File -> Open Data Folder -> MQL5/Scripts/ and copy  |
//|      this file there (make an "Argus" subfolder if you like)     |
//|   2. Tools -> MetaQuotes Language Editor -> open the file ->     |
//|      Compile (F7)                                                |
//|   3. Tools -> Options -> Expert Advisors ->                      |
//|      tick "Allow WebRequest for listed URL" and add:             |
//|        https://wyiapfxzzyzzacbqxiwq.supabase.co                  |
//|   4. Fill in InpServiceKey below (or when the input dialog       |
//|      appears), then drag the script onto any chart               |
//+------------------------------------------------------------------+
#property copyright "argus"
#property version   "1.00"
#property script_show_inputs

#include <Trade\Trade.mqh>

input string InpSupabaseUrl  = "https://wyiapfxzzyzzacbqxiwq.supabase.co"; // Supabase project URL
input string InpServiceKey   = "";     // service_role key (from config/settings.toml on the Mac)
input bool   InpDoTestTrade  = false;  // also place + close a 0.01-lot test trade
input double InpTestLots     = 0.01;   // test trade size

//+------------------------------------------------------------------+
bool HttpJson(const string method, const string path, const string json, string &response)
  {
   string url = InpSupabaseUrl + path;
   string headers = "apikey: " + InpServiceKey + "\r\n" +
                    "Authorization: Bearer " + InpServiceKey + "\r\n" +
                    "Content-Type: application/json\r\n" +
                    "Prefer: return=minimal\r\n";
   char data[];
   char result[];
   string result_headers;
   if(StringLen(json) > 0)
      StringToCharArray(json, data, 0, StringLen(json));   // no trailing null

   ResetLastError();
   int status = WebRequest(method, url, headers, 10000, data, result, result_headers);
   response = CharArrayToString(result);
   if(status == -1)
     {
      PrintFormat("WebRequest failed (error %d). Is %s in Tools -> Options -> Expert Advisors -> Allow WebRequest?",
                  GetLastError(), InpSupabaseUrl);
      return false;
     }
   if(status < 200 || status >= 300)
     {
      PrintFormat("HTTP %d from %s: %s", status, path, response);
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
string JsonEscape(string value)
  {
   StringReplace(value, "\\", "\\\\");
   StringReplace(value, "\"", "\\\"");
   return value;
  }

//+------------------------------------------------------------------+
void OnStart()
  {
   //--- 0. sanity
   if(StringLen(InpServiceKey) < 20)
     {
      Alert("Fill in the InpServiceKey input (service_role key) before running.");
      return;
     }

   //--- 1. demo-only ground rule, enforced in code
   long trade_mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(trade_mode != ACCOUNT_TRADE_MODE_DEMO)
     {
      Alert("REFUSING TO RUN: this is not a DEMO account. argus never touches real money.");
      return;
     }

   string broker  = AccountInfoString(ACCOUNT_COMPANY);
   string server  = AccountInfoString(ACCOUNT_SERVER);
   string currency= AccountInfoString(ACCOUNT_CURRENCY);
   long   login   = AccountInfoInteger(ACCOUNT_LOGIN);
   PrintFormat("connected: %I64d@%s [%s]  (DEMO)", login, server, broker);
   PrintFormat("account:   %s balance=%.2f equity=%.2f", currency,
               AccountInfoDouble(ACCOUNT_BALANCE), AccountInfoDouble(ACCOUNT_EQUITY));

   //--- 2. live tick for the chart symbol
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick))
     {
      Alert("No tick for " + _Symbol + " — is the market open / symbol visible?");
      return;
     }
   PrintFormat("tick:      %s bid=%.5f ask=%.5f", _Symbol, tick.bid, tick.ask);

   //--- 3. optional test trade: open and immediately close
   if(InpDoTestTrade)
     {
      CTrade trade;
      trade.SetExpertMagicNumber(20260806);
      if(!trade.Buy(InpTestLots, _Symbol, 0.0, 0.0, 0.0, "argus stage1 probe"))
        {
         Alert(StringFormat("test order failed: %d %s", trade.ResultRetcode(), trade.ResultComment()));
         return;
        }
      PrintFormat("opened:    %.2f %s @ %.5f (deal %I64u)",
                  InpTestLots, _Symbol, trade.ResultPrice(), trade.ResultDeal());
      Sleep(1000);
      if(!trade.PositionClose(_Symbol))
        {
         Alert("CLOSE FAILED — close the position manually in the terminal! " + trade.ResultComment());
         return;
        }
      PrintFormat("closed:    %s @ %.5f", _Symbol, trade.ResultPrice());
     }

   //--- 4. push snapshot + connection flag to the shared DB
   string broker_label = JsonEscape(broker + " (" + server + ", demo)");
   string snapshot = StringFormat(
      "{\"currency\":\"%s\",\"balance\":%.2f,\"equity\":%.2f,\"margin_used\":%.2f," +
      "\"open_pnl\":%.2f,\"today_pnl\":0,\"broker\":\"%s\"}",
      currency,
      AccountInfoDouble(ACCOUNT_BALANCE),
      AccountInfoDouble(ACCOUNT_EQUITY),
      AccountInfoDouble(ACCOUNT_MARGIN),
      AccountInfoDouble(ACCOUNT_PROFIT),
      broker_label);

   string response;
   if(!HttpJson("POST", "/rest/v1/account_snapshots", snapshot, response))
      return;

   string status_patch = "{\"broker_connected\":true,\"broker\":\"" + broker_label + "\"}";
   if(!HttpJson("PATCH", "/rest/v1/bot_status?id=eq.1", status_patch, response))
      return;

   Print("snapshot pushed — check the portal: tiles should show live numbers.");
   Print("STAGE 1 PROBE PASSED", InpDoTestTrade ? " (with test trade)" : " (connection only)");
  }
//+------------------------------------------------------------------+
