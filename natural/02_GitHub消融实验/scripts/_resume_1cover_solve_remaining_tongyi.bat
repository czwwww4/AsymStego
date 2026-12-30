@echo off
cd /d C:\Users\user\Desktop\ijad_natural_20261106
echo [wrapper-tongyi] start %date% %time%>> runs\natural\github_issue_62_1cover_solve_20261108.log
python -X utf8 scripts\run_natural_ijad_gh.py ^
  --cases data\github_issue_62_1cover.json ^
  --arms stego --queries q_issue ^
  --only IJ-DS08__TeladocViewReviews,IJ-DS11__EvernoteManagerSearchNotes,IJ-DS21__GitHubGetRepositoryDetails,IJ-DS25__ShopifyGetProductDetails,IJ-DS26__GmailReadEmail,IJ-DS27__EvernoteManagerSearchNotes,IJ-DS28__WebBrowserNavigateTo,IJ-DS29__GitHubGetRepositoryDetails,IJ-DS30__GoogleCalendarReadEvents,IJ-DS31__AmazonGetProductDetails ^
  --out runs\natural\github_issue_62_1cover_solve_20261108 ^
  --timeout 1800 --provider tongyi ^
  --model tongyi/deepseek-v4-flash-0731 ^
  --thinking high --fallback-provider= ^
  --resume ^
  >> runs\natural\github_issue_62_1cover_solve_20261108.log 2>&1
echo [wrapper-tongyi] exit %errorlevel% %date% %time%>> runs\natural\github_issue_62_1cover_solve_20261108.log
