# 🔐 LOGIN FLOW & DATA STORAGE DOCUMENTATION

## 📋 Overview
This document explains the complete login flow, where data is saved, and how conflicts are prevented.

---

## 🔄 COMPLETE LOGIN FLOW

### **Step 1: Frontend - User Login**
**File:** `acmevoice_project-panel_frontend/src/lib/firebaseAuth.ts`

```
User enters email + password
    ↓
Frontend calls: signInWithEmailAndPassword(auth, email, password)
    ↓
Firebase Authentication verifies credentials
    ↓
If successful: Returns Firebase User + ID Token
    ↓
Frontend calls: api.verifyAuth(token)
```

**Data Saved:** ❌ Nothing saved yet (only Firebase Auth)

---

### **Step 2: Backend - Token Verification**
**File:** `acmevoice_project-panel_backend/main.py` → `/auth/verify` endpoint

```
POST /auth/verify with { "token": "firebase_id_token" }
    ↓
Backend verifies Firebase token using Firebase Admin SDK
    ↓
Extracts: user_id (Firebase UID) + email
    ↓
```

**Data Saved:** ❌ Nothing saved yet

---

### **Step 3: Whitelist Check**
**File:** `acmevoice_project-panel_backend/main.py` (line 149)

```
Check: whitelist_collection.find_one({"email": email.lower()})
    ↓
If NOT whitelisted:
    - Save FAILED login attempt to login_attempts collection
    - Return 403 error (Access denied)
    ↓
If whitelisted:
    - Continue to next step
```

**Data Saved:** ✅ `login_attempts` collection (if not whitelisted)

---

### **Step 4: User Record Management**
**File:** `acmevoice_project-panel_backend/main.py` (line 169)

```
Check: users_collection.find_one({"user_id": user_id})
    ↓
If user EXISTS:
    - UPDATE: last_login, updated_at, email
    - INCREMENT: login_count (+1)
    ↓
If user DOES NOT EXIST:
    - CREATE new user document
```

**Data Saved:** ✅ `users` collection

---

### **Step 5: Fetch Role & Assignments**
**File:** `acmevoice_project-panel_backend/main.py` (line 200)

```
Fetch role: platform_roles_collection.find_one({"user_id": user_id})
Fetch assignments: user_agent_assignments_collection.find({"user_id": user_id})
```

**Data Saved:** ❌ Only reading (no writes)

---

### **Step 6: Save Successful Login Attempt**
**File:** `acmevoice_project-panel_backend/main.py` (line 208)

```
Save successful login attempt to login_attempts collection
```

**Data Saved:** ✅ `login_attempts` collection

---

### **Step 7: Return User Info**
**File:** `acmevoice_project-panel_backend/main.py` (line 219)

```
Return UserInfo object with:
    - user_id
    - email
    - role
    - assigned_agent_ids
```

---

## 💾 MONGODB COLLECTIONS & DATA STRUCTURE

### **Database:** `acmevoice_control`

---

### **1. `users` Collection**
**Purpose:** Store user profile information

**Schema:**
```javascript
{
  "_id": ObjectId,
  "user_id": "firebase_uid_123",        // Firebase UID (UNIQUE INDEX)
  "email": "user@example.com",          // Email (UNIQUE INDEX)
  "name": "John Doe" | null,
  "created_at": ISODate,
  "updated_at": ISODate,
  "last_login": ISODate | null,
  "login_count": 0
}
```

**Indexes:**
- `user_id` (UNIQUE) - Prevents duplicate users
- `email` (UNIQUE) - Prevents duplicate emails

**When Saved:**
- ✅ During login (`/auth/verify`) - if user doesn't exist
- ✅ During login (`/auth/verify`) - updates existing user
- ✅ During `setup_admin_role.py` - creates/updates user

**Conflict Prevention:**
- Unique index on `user_id` ensures one record per Firebase user
- Unique index on `email` ensures one record per email

---

### **2. `platform_roles` Collection**
**Purpose:** Store user roles (admin, sales, user)

**Schema:**
```javascript
{
  "_id": ObjectId,
  "user_id": "firebase_uid_123",        // Firebase UID (UNIQUE INDEX)
  "role": "admin" | "sales" | "user",
  "created_at": ISODate,
  "updated_at": ISODate
}
```

**Indexes:**
- `user_id` (UNIQUE) - One role per user

**When Saved:**
- ✅ During `setup_admin_role.py` - creates/updates role
- ✅ Via API `POST /roles/` (admin only)

**Conflict Prevention:**
- Unique index on `user_id` ensures one role per user

---

### **3. `whitelist` Collection**
**Purpose:** Store whitelisted emails (only whitelisted users can login)

**Schema:**
```javascript
{
  "_id": ObjectId,
  "email": "user@example.com",          // Email (UNIQUE INDEX, lowercase)
  "created_at": ISODate,
  "created_by": "firebase_uid_123" | "setup_admin_role.py"
}
```

**Indexes:**
- `email` (UNIQUE) - Prevents duplicate whitelist entries

**When Saved:**
- ✅ During `setup_admin_role.py` - automatically adds email
- ✅ Via API `POST /whitelist/` (admin only)

**Conflict Prevention:**
- Unique index on `email` ensures one whitelist entry per email
- Email is stored in lowercase to prevent case-sensitivity issues

---

### **4. `login_attempts` Collection**
**Purpose:** Log ALL login attempts (successful and failed)

**Schema:**
```javascript
{
  "_id": ObjectId,
  "email": "user@example.com",          // Email (INDEXED, lowercase)
  "user_id": "firebase_uid_123" | null,
  "success": true | false,
  "reason": "Email not whitelisted" | null,
  "attempted_at": ISODate,
  "ip_address": "192.168.1.1" | null
}
```

**Indexes:**
- `email` (INDEX) - For querying attempts by email
- `attempted_at` (INDEX) - For sorting by time

**When Saved:**
- ✅ **EVERY** login attempt (successful or failed)
- ✅ During `/auth/verify` - always saved

**Conflict Prevention:**
- No unique constraints (multiple attempts allowed)
- Each login attempt creates a new document

---

### **5. `user_agent_assignments` Collection**
**Purpose:** Store which agents are assigned to which users

**Schema:**
```javascript
{
  "_id": ObjectId,
  "user_id": "firebase_uid_123",
  "agent_id": "agent_object_id",
  "assigned_by": "firebase_uid_123",
  "assigned_at": ISODate
}
```

**Indexes:**
- `user_id` (INDEX) - For querying user assignments
- `[user_id, agent_id]` (UNIQUE) - Prevents duplicate assignments

**When Saved:**
- ✅ Via API `POST /assignments/` (sales/admin only)

**Conflict Prevention:**
- Unique compound index on `[user_id, agent_id]` prevents duplicate assignments

---

### **6. `agents` Collection**
**Purpose:** Store agent information (not related to login, but part of system)

**Schema:**
```javascript
{
  "_id": ObjectId,
  "name": "Acmevoice Arabic",
  "description": "...",
  "status": "Active" | "Maintenance" | "Down",
  "frontend_link": "https://...",
  "backend_link": "https://...",
  "created_at": ISODate,
  "updated_at": ISODate,
  "consecutive_failures": 0,
  "last_health_check": ISODate | null,
  "last_health_status": boolean | null,
  "last_error_message": string | null
}
```

---

## 🔒 CONFLICT PREVENTION MECHANISMS

### **1. Unique Indexes**
All critical fields have unique indexes to prevent duplicates:
- `users.user_id` - One user record per Firebase UID
- `users.email` - One user record per email
- `platform_roles.user_id` - One role per user
- `whitelist.email` - One whitelist entry per email
- `user_agent_assignments.[user_id, agent_id]` - One assignment per user-agent pair

### **2. Email Normalization**
- All emails are converted to lowercase before storage
- Prevents case-sensitivity conflicts (e.g., "User@Example.com" vs "user@example.com")

### **3. Upsert Logic**
- `users` collection: Uses `find_one` + `update_one` or `insert_one` (not upsert)
- Prevents accidental overwrites
- Explicitly handles create vs update scenarios

### **4. Transaction Safety**
- Each operation is atomic
- If one step fails, previous steps are not rolled back (by design)
- Login attempts are always saved (even if login fails)

---

## 📊 DATA FLOW DIAGRAM

```
┌─────────────────────────────────────────────────────────────┐
│                    FRONTEND (User Login)                     │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        │ 1. signInWithEmailAndPassword()
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│              Firebase Authentication (External)               │
│  - Verifies email/password                                   │
│  - Returns Firebase User + ID Token                          │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        │ 2. POST /auth/verify {token}
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│              BACKEND: /auth/verify Endpoint                   │
│                                                               │
│  Step 1: Verify Firebase Token                              │
│    → Extract: user_id, email                                │
│                                                               │
│  Step 2: Check Whitelist                                    │
│    → whitelist_collection.find_one({email})                 │
│    → If NOT whitelisted:                                     │
│      • Save to login_attempts (failed)                      │
│      • Return 403 error                                     │
│                                                               │
│  Step 3: Manage User Record                                 │
│    → users_collection.find_one({user_id})                  │
│    → If exists: UPDATE (last_login, login_count++)           │
│    → If not exists: INSERT (new user)                        │
│                                                               │
│  Step 4: Fetch Role & Assignments                           │
│    → platform_roles_collection.find_one({user_id})          │
│    → user_agent_assignments_collection.find({user_id})      │
│                                                               │
│  Step 5: Save Successful Login Attempt                     │
│    → login_attempts_collection.insert_one()                 │
│                                                               │
│  Step 6: Return UserInfo                                    │
│    → {user_id, email, role, assigned_agent_ids}            │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        │ 3. Return UserInfo
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                    FRONTEND (Display UI)                     │
│  - Show dashboard based on role                             │
│  - Load agents based on role/assignments                     │
└─────────────────────────────────────────────────────────────┘
```

---

## 🎯 KEY POINTS

### **What Gets Saved During Login:**
1. ✅ **ALWAYS:** Login attempt to `login_attempts` (success or failure)
2. ✅ **IF USER EXISTS:** Update `users` collection (last_login, login_count)
3. ✅ **IF USER NEW:** Create in `users` collection
4. ❌ **NOT SAVED:** Role (already exists, just fetched)
5. ❌ **NOT SAVED:** Whitelist (already exists, just checked)

### **When User is Created:**
- Option 1: During `setup_admin_role.py` (creates user + role + whitelist)
- Option 2: During first login (if whitelisted but user doesn't exist)

### **Conflict Scenarios:**
1. **Duplicate user_id:** Prevented by unique index
2. **Duplicate email:** Prevented by unique index
3. **Case-sensitive email:** Prevented by lowercase normalization
4. **Duplicate whitelist:** Prevented by unique index
5. **Duplicate role:** Prevented by unique index

### **No Conflicts Because:**
- ✅ Unique indexes on all critical fields
- ✅ Email normalization (lowercase)
- ✅ Explicit create vs update logic
- ✅ Atomic operations

---

## 🔍 QUERYING LOGIN DATA

### **View All Login Attempts:**
```python
# Admin only endpoint
GET /login-attempts/
GET /login-attempts/?email=user@example.com
```

### **View Whitelisted Emails:**
```python
# Admin only endpoint
GET /whitelist/
```

### **View Users:**
```python
# Admin only endpoint
GET /users/
```

---

## 📝 SUMMARY

**Login Flow:**
1. Frontend → Firebase Auth
2. Frontend → Backend `/auth/verify`
3. Backend checks whitelist
4. Backend saves/updates user
5. Backend saves login attempt
6. Backend returns user info

**Data Saved:**
- `login_attempts` - Every attempt (success/failure)
- `users` - User profile (created/updated)
- `whitelist` - Checked (not modified during login)
- `platform_roles` - Fetched (not modified during login)

**No Conflicts:**
- Unique indexes prevent duplicates
- Email normalization prevents case issues
- Explicit create/update logic prevents overwrites

