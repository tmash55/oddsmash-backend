# 🔐 Pipedream Environment Variables Setup

Quick guide to set up your Supabase credentials in Pipedream (same pattern as your Python scripts).

## 🎯 Why Environment Variables?

✅ **Consistent with your Python scripts** - Same pattern: `os.environ["SUPABASE_URL"]`  
✅ **Secure credential storage** - Never exposed in code  
✅ **Easy management** - Set once, use in all workflows  
✅ **Team collaboration** - Different credentials per environment  

## 🔧 Setup Steps

### 1. Get Your Supabase Credentials

**From your Supabase dashboard:**
1. Go to **Project Settings** → **API**
2. Copy these values:
   - **Project URL** (e.g., `https://your-project-id.supabase.co`)
   - **Service Role Key** (the `service_role` key, NOT the `anon` key)

### 2. Add to Pipedream Environment Variables

**In Pipedream:**
1. Go to your **Account Settings** (top right profile menu)
2. Click **Environment Variables** (left sidebar)
3. Click **Add Variable** and add:

**Variable 1:**
- **Name:** `SUPABASE_URL`
- **Value:** `https://your-project-id.supabase.co`
- **Visibility:** Can be shared (URLs are not secret)

**Variable 2:**
- **Name:** `SUPABASE_KEY`
- **Value:** `your-service-role-key-here`
- **Visibility:** Private (keep this secret!)

### 3. Verify in Component

**The component will automatically use these variables:**
```javascript
// Just like your Python scripts!
const SUPABASE_URL = process.env.SUPABASE_URL;   // ← Same as os.environ["SUPABASE_URL"]
const SUPABASE_KEY = process.env.SUPABASE_KEY;   // ← Same as os.environ["SUPABASE_KEY"]

supabase = createClient(SUPABASE_URL, SUPABASE_KEY);
```

## ✅ Verification

**Test your setup:**
1. Run the component manually
2. Check logs for: `✅ Supabase client initialized from environment variables`
3. If you see an error about missing variables, double-check the names

## 🔄 Benefits Over Props

| Method | Security | Reusability | Consistency |
|--------|----------|-------------|-------------|
| **Environment Variables** | ✅ Secure | ✅ All workflows | ✅ Matches Python |
| Component Props | ❌ Visible in code | ❌ Per component | ❌ Different pattern |

## 🚨 Important Notes

### Service Role vs Anon Key
- ✅ **Use Service Role Key** - Has full database access for inserts/updates
- ❌ **Don't use Anon Key** - Limited permissions, may cause errors

### Key Security
- ✅ **Service role keys are powerful** - Keep them secret
- ✅ **Use Pipedream's encryption** - Variables are encrypted at rest
- ✅ **Rotate keys regularly** - Generate new keys periodically

### Variable Names
- ✅ **Use exact names:** `SUPABASE_URL` and `SUPABASE_KEY`
- ✅ **Case sensitive** - Must match exactly
- ✅ **No typos** - Double-check spelling

## 🔧 Troubleshooting

### "Missing Supabase environment variables" Error
**Causes:**
- Variable names don't match exactly
- Variables not set in account settings
- Typos in variable names

**Solutions:**
1. Check variable names: `SUPABASE_URL` and `SUPABASE_KEY`
2. Verify variables exist in Account Settings
3. Re-run the workflow

### "Failed to initialize Supabase client" Error
**Causes:**
- Invalid URL format
- Wrong service key
- Network connectivity issues

**Solutions:**
1. Verify URL format: `https://project-id.supabase.co`
2. Double-check service role key (not anon key)
3. Test credentials in Supabase dashboard

### Permission Errors
**Causes:**
- Using anon key instead of service role key
- Service role doesn't have table permissions

**Solutions:**
1. Use service role key from API settings
2. Check table permissions in Supabase

## 🎯 Success Checklist

- [ ] SUPABASE_URL set in environment variables
- [ ] SUPABASE_KEY set in environment variables (service role)
- [ ] Variable names match exactly (case sensitive)
- [ ] Test workflow runs without credential errors
- [ ] Component logs show "Supabase client initialized"

---

🎉 **You're all set!** Your component now uses the same credential pattern as your Python scripts, making it consistent across your entire data pipeline.