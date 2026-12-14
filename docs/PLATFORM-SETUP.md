# Connecting YouTube, Instagram, Facebook and TikTok

Each platform only lets apps post through its official API after you register a developer app.
You do this once. Replace `APP` below with the app address (for example `https://d123.cloudfront.net`).

| Platform | Redirect URI to register |
|---|---|
| YouTube | `APP/api/oauth/youtube/callback` |
| Instagram and Facebook | `APP/api/oauth/instagram/callback` and `APP/api/oauth/facebook/callback` |
| TikTok | `APP/api/oauth/tiktok/callback` |

## YouTube (Google Cloud)

1. Go to console.cloud.google.com, create a project called Cutline.
2. APIs and Services, Library: enable **YouTube Data API v3** and **YouTube Analytics API**.
3. OAuth consent screen: External, add your Google account as a test user, add the scopes
   `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly`.
4. Credentials, Create credentials, OAuth client ID, type **Web application**, add the redirect URI.
5. Keep the Client ID and Client secret for the last step.

Limits: until Google verifies the app, it stays in "Testing" (logins last 7 days, then reconnect) and
videos uploaded by unverified apps are locked to private. Submit the app for verification and a
YouTube API audit to post publicly.

## Instagram and Facebook (Meta)

1. Your Instagram account must be **Professional** (Creator or Business) and linked to a Facebook Page.
2. Go to developers.facebook.com, Create app, type **Business**.
3. Add the products **Facebook Login for Business** and **Instagram** (API with Facebook login).
4. In Facebook Login settings, add both redirect URIs.
5. App settings, Basic: copy App ID and App secret.
6. While the app is in Development mode it works for you (an app admin) without review.
   App Review is needed only if other people will use it.

## TikTok

1. Go to developers.tiktok.com, create an app.
2. Add **Login Kit** and **Content Posting API**; scopes `user.info.basic`, `user.info.stats`,
   `video.upload`, `video.list`. Add the redirect URI.
3. Copy the Client key and Client secret.

Videos go to your TikTok inbox as drafts; you tap post in TikTok. Direct posting needs TikTok's
Content Posting API audit; until then TikTok only allows private posts from new apps.

## Last step: save the keys

In a shell with admin access to the AWS account:

```sh
./scripts/set_platform_keys.sh
```

It asks for each key (input is hidden) and stores it encrypted in AWS Systems Manager. Then open the
app, Settings, and press Connect.
