// 网页账号存系统钥匙串：别的程序要读，系统会先问用户。
#import <Foundation/Foundation.h>
#import <Security/Security.h>

static NSMutableDictionary *query(NSDictionary *more) {
    NSMutableDictionary *all = [@{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"com.tower.lite.logins"} mutableCopy];
    [all addEntriesFromDictionary:more];
    return all;
}

char *towerVaultNames(void) {
    CFTypeRef found = NULL;
    NSMutableArray *names = [NSMutableArray new];
    if (SecItemCopyMatching((CFDictionaryRef)query(@{(id)kSecReturnAttributes: @YES, (id)kSecMatchLimit: (id)kSecMatchLimitAll}), &found) == errSecSuccess)
        for (NSDictionary *one in CFBridgingRelease(found))
            if (one[(id)kSecAttrAccount]) [names addObject:one[(id)kSecAttrAccount]];
    NSData *raw = [NSJSONSerialization dataWithJSONObject:names options:0 error:nil];
    return strdup([[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding].UTF8String);
}

char *towerVaultRead(const char *name) {
    CFTypeRef found = NULL;
    if (SecItemCopyMatching((CFDictionaryRef)query(@{(id)kSecAttrAccount: @(name), (id)kSecReturnData: @YES}), &found) != errSecSuccess) return strdup("");
    return strdup([[NSString alloc] initWithData:CFBridgingRelease(found) encoding:NSUTF8StringEncoding].UTF8String ?: "");
}

// 返回系统给的错误码，0 是成了
int towerVaultWrite(const char *name, const char *text) {
    NSDictionary *one = query(@{(id)kSecAttrAccount: @(name)});
    if (!*text) {
        OSStatus gone = SecItemDelete((CFDictionaryRef)one);
        return gone == errSecItemNotFound ? 0 : gone;
    }
    NSData *data = [@(text) dataUsingEncoding:NSUTF8StringEncoding];
    OSStatus said = SecItemUpdate((CFDictionaryRef)one, (CFDictionaryRef)@{(id)kSecValueData: data});
    if (said != errSecItemNotFound) return said;
    return SecItemAdd((CFDictionaryRef)query(@{(id)kSecAttrAccount: @(name), (id)kSecValueData: data, (id)kSecAttrLabel: [@"Tower 网页账号 " stringByAppendingString:@(name)]}), NULL);
}
