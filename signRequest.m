// Prints {"timestamp": ..., "signature": ...} for Apple's podcast token service.
//
// The service only issues tokens for requests signed by macOS's private
// AppleMediaServices framework. This asks that framework to sign one, the same
// way the Podcasts app does. fetchTranscripts.py compiles and runs it.
// It reads no account data and does not use the Keychain.
//
// Method and signed fields are from Alex Beals' write-up:
// https://blog.alexbeals.com/posts/downloading-arbitrary-apple-podcast-episode-transcripts
//
// Private API: a macOS update may break it. Known to work on macOS 15.8.3.

#import <Foundation/Foundation.h>
#import <dlfcn.h>

@interface NSObject (PrivateAPI)
+ (id)defaultSession;                        // AMSMescalSession
- (id)signData:(NSData *)data bag:(id)bag;   // AMSMescalSession -> AMSPromise
- (id)resultWithTimeout:(double)seconds error:(NSError **)error;  // AMSPromise
@end

static int fail(NSString *message) {
    fprintf(stderr, "signRequest: %s\n", message.UTF8String);
    return 1;
}

int main(void) {
    @autoreleasepool {
        NSString *dir = @"/System/Library/PrivateFrameworks";
        for (NSString *name in @[@"AppleMediaServices", @"PodcastsFoundation"]) {
            NSString *path = [NSString stringWithFormat:@"%@/%@.framework/%@", dir, name, name];
            if (!dlopen(path.UTF8String, RTLD_LAZY)) return fail(@(dlerror()));
        }
        Class sessionClass = NSClassFromString(@"AMSMescalSession");
        Class bagClass = NSClassFromString(@"IMURLBag");
        if (![sessionClass respondsToSelector:@selector(defaultSession)] ||
            ![sessionClass instancesRespondToSelector:@selector(signData:bag:)] || !bagClass) {
            return fail(@"this macOS version lacks the expected private API");
        }

        NSString *timestamp = [[NSISO8601DateFormatter new] stringFromDate:[NSDate date]];
        // The service checks these values, concatenated in this order (the
        // framework's own signing policy for "apiToken"). The storefront and client
        // ID must match the request fetchTranscripts.py sends.
        NSString *payload = [NSString stringWithFormat:@"%@%@%@",
                             @"143441-1,42 t:podcasts1", timestamp, @"com.apple.podcasts.macos"];
        @try {
            id promise = [[sessionClass defaultSession]
                signData:[payload dataUsingEncoding:NSUTF8StringEncoding] bag:[bagClass new]];
            NSError *error = nil;
            NSData *signature = [promise resultWithTimeout:30 error:&error];
            if (![signature isKindOfClass:NSData.class]) {
                return fail(error.description ?: @"no signature returned");
            }
            NSDictionary *out = @{@"timestamp": timestamp,
                                  @"signature": [signature base64EncodedStringWithOptions:0]};
            NSData *json = [NSJSONSerialization dataWithJSONObject:out options:0 error:nil];
            fwrite(json.bytes, 1, json.length, stdout);
            putchar('\n');
        } @catch (NSException *e) {
            return fail(e.description);
        }
    }
    return 0;
}
